"""Dispatch only predeclared holes of an interrupted live variant, never a new arm."""

import argparse
import asyncio
from contextlib import AsyncExitStack
import os
from pathlib import Path
import re
import time

import httpx

from workflows.evals.hindsight_integration.assessment_arms import (
    BINDING_KIND,
    Postflight,
)
from workflows.evals.hindsight_integration.casebook import (
    VARIANT_PERSONA,
    WORKFLOW_ROOT,
)
from workflows.evals.hindsight_integration.live_bindings import (
    assessment_defaults,
    assessment_environment_identity,
    preflight,
)
from workflows.evals.hindsight_integration.live_runner import (
    ASSESSMENT_CHECKPOINT_RESERVE,
    capture_traffic,
    require_admission,
)
from workflows.evals.hindsight_integration.operations import Lease
from workflows.evals.hindsight_integration.product_slot import (
    run_product_slot,
    safe_failure,
)
from workflows.evals.hindsight_integration.public_http import PublicRecordingTransport
from workflows.evals.hindsight_integration.records import (
    read_json,
    seal,
    utc_now,
    write_new,
)
from workflows.evals.hindsight_integration.report import write_report
from workflows.evals.hindsight_integration.reviews import review_template
from workflows.evals.hindsight_integration.runs import prepare_run, start_attempt
from workflows.evals.hindsight_integration.wire_capture import require

from .evidence import (
    EXCLUDED,
    controller_identity,
    invocation,
    load_history,
    verify_plan,
)


ROOT = Path("/activation")
EVIDENCE = Path("/evidence")
SLOT_SECONDS = 1200
FINISH_SECONDS = 180
RESERVE = ASSESSMENT_CHECKPOINT_RESERVE
URLS = {
    "api": "http://ade-api:8000",
    "router": "http://model-router:8010",
    "native": "http://hindsight:8888",
}


def window(count):
    return 240 + count * (SLOT_SECONDS + 30) + FINISH_SECONDS + RESERVE


def owned(name):
    require(re.fullmatch(r"[a-z][a-z0-9-]{0,79}", name), "invalid_owned_name")
    path = EVIDENCE / name
    require(path.resolve() == path, "linked_evidence_path")
    return path


def claim(declaration):
    prior = declaration["members"][-1]["report"]
    require(re.fullmatch(r"[a-f0-9]{64}", prior), "invalid_prior_report")
    write_new(
        EVIDENCE / f"recovery-of-{prior}.json", seal("variant-recovery", declaration)
    )


def operator_client(service, folder, keys):
    return httpx.AsyncClient(
        base_url=URLS[service],
        headers={"Authorization": "Bearer " + keys[service]},
        transport=PublicRecordingTransport(folder / (service + "-http")),
        timeout=30,
    )


async def freeze(out, history, keys):
    anchor = history.anchor
    arm = anchor.assessment_arm
    async with asyncio.timeout(240), AsyncExitStack() as stack:
        clients = [
            await stack.enter_async_context(operator_client(s, out / "preflight", keys))
            for s in ("api", "router", "native")
        ]
        stock, observed = await preflight(*clients, source=arm.source, assessment=True)
        observed["assessment_defaults"] = await assessment_defaults(
            clients[0], stock, persona_key=VARIANT_PERSONA
        )
        require(
            stock == history.base.run.runtime
            and assessment_environment_identity(observed)
            == history.base.environment_identity,
            "supplement_environment_changed",
        )
    runtime = anchor.runtime
    record = seal(
        "product-environment-binding",
        {
            "source": arm.source,
            "runtime": runtime.model_dump(mode="json"),
            "observed": observed,
        },
    )
    write_new(out / "environment.json", record)
    plan = prepare_run(
        out / "run",
        run_id=out.name,
        mode="live_capture",
        runtime=runtime,
        repeats=anchor.repeats,
        case_ids=[c.case_id for c in anchor.cases],
        evaluator_revision=anchor.evaluator_revision,
        suite_name=anchor.suite_revision,
        assessment_arm=arm.model_copy(update={"environment_sha256": record["sha256"]}),
    )
    verify_plan(history, plan)
    return plan


async def collect(out, plan, history, keys, admit):
    remaining = [item["attempt"] for item in history.missing]
    for case in plan.cases:
        for repeat in range(1, plan.repeats + 1):
            name = f"{case.case_id}-r{repeat:03d}"
            if name not in remaining:
                continue
            require(
                name == remaining.pop(0) and name not in history.selected,
                "undeclared_slot",
            )
            admit(SLOT_SECONDS + 30 + FINISH_SECONDS + RESERVE)
            path = start_attempt(out / "run", case.case_id, repeat)
            async with asyncio.timeout(SLOT_SECONDS):
                observed, issues = await run_product_slot(
                    path=path,
                    case=case,
                    repeat=repeat,
                    runtime=plan.runtime,
                    source=plan.assessment_arm.source,
                    api_url=URLS["api"],
                    api_key=keys["api"],
                    router_url=URLS["router"],
                    router_key=keys["router"],
                    timeout=SLOT_SECONDS,
                    known_sessions=history.sessions,
                    before_turn=lambda: admit(180 + FINISH_SECONDS + RESERVE),
                )
            write_new(path / "human-review-template.json", review_template(path))
            print(name, observed.status, issues, flush=True)
            require(
                not issues
                or (
                    observed.error == EXCLUDED
                    and "incomplete_generation_input" in issues
                ),
                "unexpected_recovery_failure",
            )
    require(not remaining, "missing_declared_dispatch")
    admit(FINISH_SECONDS + RESERVE)
    async with (
        asyncio.timeout(60),
        operator_client("api", out / "postflight", keys) as api,
    ):
        defaults = await assessment_defaults(
            api, plan.runtime, persona_key=VARIANT_PERSONA
        )
    require(
        defaults == history.base.environment_identity["assessment_defaults"],
        "changed_post_recovery_defaults",
    )
    write_new(
        out / "postflight.json",
        seal(
            "mandarin-live-v1-postflight",
            Postflight(checked_at=utc_now(), defaults=defaults),
        ),
    )


async def dispatch(original, variants, name, revision):
    controller = controller_identity(revision)
    require(
        Path(__file__).resolve().parent
        == Path("/controller") / revision / "variant_recovery"
        and WORKFLOW_ROOT == Path("/app/workflows/evals/hindsight_integration"),
        "use_the_separate_read_only_controller_and_admitted_evaluator",
    )
    out = owned(name)
    require(not out.exists(), "new_recovery_root_required")
    lease = Lease.load(ROOT)

    def admit(seconds):
        require_admission(ROOT, lease, seconds)

    admit(window(1))
    prior = [owned(v) for v in variants]
    history = load_history(owned(original), prior, controller)
    source = history.anchor.assessment_arm.source
    require(
        source["activation_id"] == lease.activation_id
        and source["source_revision"]
        == lease.source_revision
        == os.environ["ADE_INTEGRATION_SOURCE_REVISION"]
        and source["source_fingerprint"]
        == os.environ["ADE_INTEGRATION_SOURCE_FINGERPRINT"],
        "recovery_does_not_match_active_image",
    )
    keys = {}
    for service, alias in (
        ("api", "API"),
        ("router", "ROUTER"),
        ("native", "HINDSIGHT"),
    ):
        prefix = f"ADE_INTEGRATION_{alias}"
        require(
            os.environ[prefix + "_URL"] == URLS[service], "unexpected_recovery_route"
        )
        keys[service] = os.environ[prefix + "_KEY"]
    guard = read_json(EVIDENCE / (name + "-precheck.json"))
    declaration = history.declaration(name, controller, guard, utc_now())
    admit(window(len(history.missing)))
    claim(declaration)
    out.mkdir(mode=0o700)
    write_new(out / "recovery.json", seal("variant-recovery", declaration))
    write_new(out / "pre-recovery.json", guard)
    write_new(out / "invocation.json", {**invocation(history.anchor), "run_id": name})
    write_new(out / "manager-binding.json", seal(BINDING_KIND, history.manager))
    print("Predeclared", name, len(history.missing), "missing slots", flush=True)
    prepared = False
    try:
        plan = await freeze(out, history, keys)
        prepared = True
        await collect(out, plan, history, keys, admit)
    except Exception as exc:
        write_new(
            out / "failure.json", {"error": safe_failure(exc), "time": time.time()}
        )
        raise
    finally:
        try:
            async with asyncio.timeout(120):
                await capture_traffic(out, URLS["router"], keys["router"])
        finally:
            if prepared:
                write_report(out / "run", out / "report")
    proof = load_history(owned(original), [*prior, out], controller)
    print("First-valid coverage", len(proof.selected), "of 10; UNREVIEWED", flush=True)
    if proof.missing:
        raise SystemExit(2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--controller-revision", required=True)
    parser.add_argument("--original", required=True)
    parser.add_argument("--variant", action="append", required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    asyncio.run(
        dispatch(args.original, args.variant, args.run_id, args.controller_revision)
    )


if __name__ == "__main__":
    main()
