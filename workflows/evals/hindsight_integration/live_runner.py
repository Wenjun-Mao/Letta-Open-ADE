"""Run Stage 1 or one frozen live Mandarin arm as the candidate operator."""

import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import time

import httpx

from .assessment_arms import (
    BINDING_KIND,
    ManagerBinding,
    Postflight,
    bind_variant,
    load_complete_arm,
)
from .casebook import (
    LIVE_CHOICE_IDS,
    LIVE_CHOICE_REPEATS,
    LIVE_CHOICE_SUITE,
    ORIGINAL_PERSONA,
    VARIANT_PERSONA,
    load_live_choice_suite,
    load_suite,
)
from .live_bindings import (
    assessment_defaults,
    assessment_environment_identity,
    preflight,
    wire_records,
)
from .models import AssessmentArm
from .operations import Lease
from .product_slot import run_product_slot, safe_failure
from .public_http import PublicRecordingTransport
from .records import model_from_json, read_json, seal, utc_now, write_new
from .report import write_report
from .reviews import review_template
from .runs import prepare_run, start_attempt
from .startup import require_supervision
from .wire_capture import require


CASES = ("q01-relevant", "q02-correction", "q02-change")
# Strictly more than the maximum allowed checkpoint drain plus its 20-minute reserve.
ASSESSMENT_CHECKPOINT_RESERVE = 300 + 1200 + 1


def require_admission(activation_root, lease, seconds):
    if (
        activation_root / "closed.json"
    ).exists() or time.time() + seconds >= lease.dispatch_deadline:
        raise ValueError("Product work will not fit the unclosed activation window")
    require_supervision(activation_root, lease, now=time.time())


async def run_live(
    root: Path,
    *,
    activation_root: Path,
    run_id: str,
    slot_timeout=1200,
    arm=None,
    baseline_root=None,
    manager_binding=None,
):
    if (
        not re.fullmatch(r"[a-z][a-z0-9-]{0,79}", run_id)
        or not 600 <= slot_timeout <= 1800
    ):
        raise ValueError("Use the bounded approved six-slot demonstration contract")
    if (
        arm not in {None, "original", "variant"}
        or (
            (arm == "variant")
            != (baseline_root is not None and manager_binding is not None)
        )
        or (
            arm != "variant"
            and (baseline_root is not None or manager_binding is not None)
        )
    ):
        raise ValueError("Only a variant arm takes both baseline and manager binding")
    cases = LIVE_CHOICE_IDS if arm else CASES
    repeats = LIVE_CHOICE_REPEATS if arm else 2
    slots = len(cases) * repeats
    reserve = ASSESSMENT_CHECKPOINT_RESERVE if arm else 0
    if arm:
        load_live_choice_suite()
    lease = Lease.load(activation_root)
    revision = os.environ["ADE_INTEGRATION_SOURCE_REVISION"]
    fingerprint = os.environ["ADE_INTEGRATION_SOURCE_FINGERPRINT"]
    if revision != lease.source_revision or not re.fullmatch(
        r"[a-f0-9]{64}", fingerprint
    ):
        raise ValueError("Product runner does not match the activation source")
    urls = {
        "api": os.environ["ADE_INTEGRATION_API_URL"],
        "router": os.environ["ADE_INTEGRATION_ROUTER_URL"],
        "native": os.environ["ADE_INTEGRATION_HINDSIGHT_URL"],
    }
    if urls != {
        "api": "http://ade-api:8000",
        "router": "http://model-router:8010",
        "native": "http://hindsight:8888",
    }:
        raise ValueError("Use only the isolated candidate's internal service endpoints")
    source = {
        "source_revision": revision,
        "source_fingerprint": fingerprint,
        "source_dirty": "false",
        "activation_id": lease.activation_id,
    }
    base = manager_envelope = variant_runtime = None
    persona_key = VARIANT_PERSONA if arm == "variant" else ORIGINAL_PERSONA
    if arm == "variant":
        base = load_complete_arm(baseline_root, "original")
        require(
            base.run.assessment_arm.source == source and base.run.run_id != run_id,
            "variant_must_match_baseline_activation_and_use_a_new_run_id",
        )
        manager = model_from_json(ManagerBinding, read_json(manager_binding))
        variant_runtime = bind_variant(base, manager, by=utc_now())
        manager_envelope = seal(BINDING_KIND, manager)
    known_sessions = set(base.sessions) if base else set()
    window = slots * slot_timeout + 240
    if arm:
        window += slots * 30 + 120 + reserve
    require_admission(activation_root, lease, window)
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    write_new(
        root / "invocation.json",
        {
            "source": source,
            "cases": list(cases),
            "repeats": repeats,
            "slot_timeout_seconds": slot_timeout,
            "scope": LIVE_CHOICE_SUITE if arm else "approved_stage1_demonstration",
            "character_review": "UNREVIEWED",
            **({"run_id": run_id, "arm": arm} if arm else {}),
        },
    )
    if manager_envelope is not None:
        write_new(root / "manager-binding.json", manager_envelope)
    keys = {
        "api": os.environ["ADE_INTEGRATION_API_KEY"],
        "router": os.environ["ADE_INTEGRATION_ROUTER_KEY"],
        "native": os.environ["ADE_INTEGRATION_HINDSIGHT_KEY"],
    }
    prepared = False
    try:
        async with (
            httpx.AsyncClient(
                base_url=urls["api"],
                headers={"Authorization": "Bearer " + keys["api"]},
                transport=PublicRecordingTransport(root / "preflight/api-http"),
                timeout=30,
            ) as api,
            httpx.AsyncClient(
                base_url=urls["router"],
                headers={"Authorization": "Bearer " + keys["router"]},
                transport=PublicRecordingTransport(root / "preflight/router-http"),
                timeout=30,
            ) as router,
            httpx.AsyncClient(
                base_url=urls["native"],
                headers={"Authorization": "Bearer " + keys["native"]},
                transport=PublicRecordingTransport(root / "preflight/native-http"),
                timeout=30,
            ) as native,
        ):
            async with asyncio.timeout(240 if arm else None):
                runtime, environment = await preflight(
                    api,
                    router,
                    native,
                    source=source,
                    **({"assessment": True} if arm else {}),
                )
                if arm:
                    environment["assessment_defaults"] = await assessment_defaults(
                        api, runtime, persona_key=persona_key
                    )
                    if base:
                        require(
                            assessment_environment_identity(environment)
                            == base.environment_identity,
                            "variant_environment_differs_from_original",
                        )
                        runtime = variant_runtime
        environment_record = seal(
            "product-environment-binding",
            {
                "source": source,
                "runtime": runtime.model_dump(mode="json"),
                "observed": environment,
            },
        )
        write_new(
            root / "environment.json",
            environment_record,
        )
        arm_binding = (
            AssessmentArm(
                role=arm,
                persona_key=persona_key,
                source=source,
                environment_sha256=environment_record["sha256"],
                baseline_report_sha256=base.report_sha256 if base else None,
                manager_binding_sha256=manager_envelope["sha256"]
                if manager_envelope
                else None,
            )
            if arm
            else None
        )
        plan = prepare_run(
            root / "run",
            run_id=run_id,
            mode="live_capture",
            runtime=runtime,
            repeats=repeats,
            case_ids=list(cases),
            evaluator_revision=revision,
            suite_name=LIVE_CHOICE_SUITE if arm else None,
            assessment_arm=arm_binding,
        )
        if base:
            require(
                plan.evaluator_files_sha256 == base.run.evaluator_files_sha256,
                "variant_evaluator_files_differ_from_original",
            )
        (root / "run").chmod(0o700)
        prepared = True
        for case in plan.cases:
            for repeat in range(1, plan.repeats + 1):
                require_admission(activation_root, lease, slot_timeout + 30 + reserve)
                path = start_attempt(root / "run", case.case_id, repeat)
                async with asyncio.timeout(slot_timeout if arm else None):
                    observation, issues = await run_product_slot(
                        path=path,
                        case=case,
                        repeat=repeat,
                        runtime=runtime,
                        source=source,
                        api_url=urls["api"],
                        api_key=keys["api"],
                        router_url=urls["router"],
                        router_key=keys["router"],
                        timeout=slot_timeout,
                        known_sessions=known_sessions if arm else None,
                        before_turn=lambda: require_admission(
                            activation_root, lease, reserve + 180
                        ),
                    )
                write_new(path / "human-review-template.json", review_template(path))
                print(
                    json.dumps(
                        {
                            "case_id": case.case_id,
                            "repeat": repeat,
                            "execution_status": observation.status,
                            "stage": observation.stage,
                            "mechanical_issues": issues,
                            "character_review": "UNREVIEWED",
                        }
                    ),
                    flush=True,
                )
                if arm and issues:
                    raise ValueError(
                        "mechanically_invalid_assessment_slot_start_a_fresh_full_arm"
                    )
        if arm:
            require_admission(activation_root, lease, reserve + 60)
            async with (
                asyncio.timeout(60),
                httpx.AsyncClient(
                    base_url=urls["api"],
                    headers={"Authorization": "Bearer " + keys["api"]},
                    transport=PublicRecordingTransport(root / "postflight/api-http"),
                    timeout=30,
                ) as api,
            ):
                defaults = await assessment_defaults(
                    api, runtime, persona_key=persona_key
                )
            require(
                defaults == environment["assessment_defaults"],
                "assessment_defaults_changed",
            )
            write_new(
                root / "postflight.json",
                seal(
                    "mandarin-live-v1-postflight",
                    Postflight(checked_at=utc_now(), defaults=defaults),
                ),
            )
    except Exception as exc:
        write_new(
            root / "failure.json", {"error": safe_failure(exc), "time": time.time()}
        )
        raise
    finally:
        try:
            async with asyncio.timeout(60 if arm else None):
                await capture_traffic(root, urls["router"], keys["router"])
        except TimeoutError:
            write_new(
                root / "traffic/failure.json",
                {"error": "assessment_traffic_snapshot_timeout"},
            )
        if prepared:
            report = write_report(root / "run", root / "report")
            print(
                json.dumps(
                    {
                        "reported_slots": len(report["attempts"]),
                        "report": str(root / "report"),
                        "character_review": "UNREVIEWED",
                    }
                ),
                flush=True,
            )
    if arm:
        load_complete_arm(root, arm)
    return report


async def capture_traffic(root, router_url, router_key):
    started = time.time()
    try:
        async with httpx.AsyncClient(
            base_url=router_url,
            headers={"Authorization": "Bearer " + router_key},
            transport=PublicRecordingTransport(root / "traffic/router-http"),
            timeout=30,
        ) as router:
            records = await wire_records(router)
        write_new(
            root / "traffic/snapshot.json",
            seal(
                "product-traffic-snapshot",
                {
                    "started_at": started,
                    "finished_at": time.time(),
                    "records": records,
                    "missing_outcome_request_ids": [
                        row["request"]["request_id"]
                        for row in records
                        if row["outcome"] is None
                    ],
                    "limitation": (
                        "Time-bounded observation of all candidate Router traffic; "
                        "native work may continue. Not a quiescent closeout or billing receipt."
                    ),
                },
            ),
        )
    except Exception as exc:
        write_new(
            root / "traffic/failure.json",
            {"error": safe_failure(exc), "started_at": started, "time": time.time()},
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--activation-root", type=Path, default=Path("/activation"))
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--slot-timeout", type=int, default=1200)
    parser.add_argument("--arm", choices=("original", "variant"))
    parser.add_argument(
        "--baseline-root", type=Path, help="Complete original export, variant only"
    )
    parser.add_argument(
        "--manager-binding",
        type=Path,
        help="Private ManagerBinding JSON, with Prompt Center readback after reviewing the baseline",
    )
    args = parser.parse_args()
    load_suite()
    asyncio.run(
        run_live(
            args.out,
            activation_root=args.activation_root,
            run_id=args.run_id,
            slot_timeout=args.slot_timeout,
            arm=args.arm,
            baseline_root=args.baseline_root,
            manager_binding=args.manager_binding,
        )
    )


if __name__ == "__main__":
    main()
