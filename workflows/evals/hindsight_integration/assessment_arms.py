"""PC-12 live contrast admission and offline validation of private arm exports."""

import argparse
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, Field

from .casebook import ORIGINAL_PERSONA, VARIANT_PERSONA
from .checks import reject_sensitive_fields
from .live_artifacts import referenced_file, verify_arm_traffic
from .live_bindings import assessment_environment_identity, bind_assessment_persona
from .live_capture_contracts import (
    FileReference,
    ProductCollection,
    ProductSlotManifest,
)
from .live_readbacks import session_identities
from .models import Capture, Digest, Record, Run, RuntimeBinding, Text
from .records import digest, load_sealed, model_from_json, read_json, seal
from .report import build_report, report_markdown
from .runs import load_run
from .wire_capture import require


BINDING_KIND = "mandarin-live-v1-manager-binding"


class Environment(Record):
    source: dict[str, str]
    runtime: RuntimeBinding
    observed: dict


class Postflight(Record):
    checked_at: AwareDatetime
    defaults: dict


class InputReview(Record):
    attempt: Text
    capture_sha256: Digest
    answer_request_id: Text
    preference_at_answer: Literal["present", "absent", "uncertain", "not_applicable"]
    rationale: Text


class ManagerBinding(Record):
    schema_version: Literal[1]
    baseline_report_sha256: Digest
    reviewed_at: AwareDatetime
    reviewer: Text
    inputs: list[InputReview] = Field(min_length=10, max_length=10)
    parent_key: Literal["chat_linxiaotang"]
    parent_sha256: Digest
    style_addition: Text
    variant_readback: dict


class FinalOriginalReadback(Record):
    activation_id: Text
    checked_at: AwareDatetime
    persona: dict


@dataclass
class CompleteArm:
    run: Run
    report_sha256: str
    rows: list[dict]
    workspace: str
    sessions: set[tuple[str, str]]
    execution_ids: set[tuple[str, str]]
    wire_controls_sha256: str
    environment_identity: dict
    finished_at: datetime


def load_complete_arm(root: Path, role: Literal["original", "variant"]) -> CompleteArm:
    plan_root = root / "run"
    run, _ = load_run(plan_root)
    arm = run.assessment_arm
    require(arm is not None and arm.role == role, "wrong_live_assessment_arm")
    invocation = read_json(root / "invocation.json")
    require(
        invocation["run_id"] == run.run_id
        and invocation["source"] == arm.source
        and invocation["scope"] == run.suite_revision
        and invocation["arm"] == role
        and invocation["cases"] == [case.case_id for case in run.cases]
        and invocation["repeats"] == run.repeats
        and not (root / "failure.json").exists(),
        "assessment_invocation_mismatch_or_failure",
    )
    environment, env_sha = load_sealed(
        root / "environment.json", "product-environment-binding", Environment
    )
    reject_sensitive_fields(environment.model_dump(mode="json"))
    post, _ = load_sealed(
        root / "postflight.json", "mandarin-live-v1-postflight", Postflight
    )
    require(
        env_sha == arm.environment_sha256
        and environment.source == arm.source
        and environment.runtime == run.runtime
        and post.defaults == environment.observed["assessment_defaults"],
        "assessment_environment_or_defaults_mismatch",
    )
    report = build_report(plan_root)
    envelope = seal("assessment-report", report)
    require(
        read_json(root / "report/report.json") == envelope
        and (root / "report/report.md").read_bytes()
        == report_markdown(report).encode(),
        "assessment_report_drift",
    )
    sessions, execution_ids, workspaces, wire_controls = set(), set(), set(), set()
    captured = {}
    rows = []
    for row in report["attempts"]:
        require(
            row.get("execution_status") == "completed" and not row["mechanical_issues"],
            "incomplete_assessment_arm_use_a_fresh_full_run",
        )
        path = plan_root / "attempts" / row["attempt"]
        capture, capture_sha = load_sealed(
            path / "capture.json", "assessment-capture", Capture
        )
        require(
            capture_sha == row["capture_sha256"]
            and run.prepared_at <= capture.captured_at <= post.checked_at,
            "assessment_capture_identity_or_chronology_mismatch",
        )
        observation = capture.observation
        provenance = observation.product_capture
        require(provenance is not None, "missing_assessment_product_capture")
        manifest_path = referenced_file(
            path,
            FileReference(
                path=provenance.manifest_file, file_sha256=provenance.file_sha256
            ),
        )
        manifest, _ = load_sealed(manifest_path, "product-slot", ProductSlotManifest)
        readbacks = observation.memory_snapshot
        identities = session_identities(
            readbacks["source_session"], readbacks["probe_session"]
        )
        require(
            identities.isdisjoint(sessions), "assessment_relationship_identity_reused"
        )
        sessions.update(identities)
        workspaces.add(manifest.scope["workspace_id"])
        for phase in manifest.collections:
            collection_path = referenced_file(path, phase)
            collection, _ = load_sealed(
                collection_path, "product-run-collection", ProductCollection
            )
            ids = [("run", phase.run_id)]
            for wire in collection.wires:
                ids.append(("router_request", wire["request"]["request_id"]))
                captured[wire["request"]["request_id"]] = digest(wire)
                wire_controls.add(
                    digest(
                        {
                            key: val
                            for key, val in wire["request"]["body"].items()
                            if key != "messages"
                        }
                    )
                )
            require(
                len(set(ids)) == len(ids) and execution_ids.isdisjoint(ids),
                "assessment_execution_identity_reused",
            )
            execution_ids.update(ids)
            if phase.phase == "probe":
                (success,) = [
                    item["id"]
                    for item in collection.export["saved_attempts"]
                    if item["status"] == "succeeded"
                ]
                answer = [
                    wire["request"]["request_id"]
                    for wire in collection.wires
                    if wire["request"]["metadata"]["attempt_id"] == success
                    and wire["request"]["metadata"]["role"] == "conversation"
                ]
                # Validation orders requests by ADE continuation number, not Router pagination.
                ordered = read_json(collection_path.parent / "validation.json")[
                    "requests"
                ]
                answer_id = [
                    item["router_request_id"]
                    for item in ordered
                    if item["router_request_id"] in answer
                ][-1]
                rows.append(
                    {
                        "attempt": row["attempt"],
                        "case_id": row["case_id"],
                        "repeat": row["repeat"],
                        "capture_sha256": capture_sha,
                        "reply": observation.reply,
                        "answer_request_id": answer_id,
                        "probe_collection": collection_path.relative_to(
                            root
                        ).as_posix(),
                    }
                )
    require(
        len(rows) == 10 and len(workspaces) == len(wire_controls) == 1,
        "assessment_schedule_workspace_or_wire_controls_drift",
    )
    verify_arm_traffic(root, captured)
    return CompleteArm(
        run,
        envelope["sha256"],
        rows,
        workspaces.pop(),
        sessions,
        execution_ids,
        wire_controls.pop(),
        assessment_environment_identity(environment.observed),
        post.checked_at,
    )


def require_persona_readback(record: dict, key: str, runtime: RuntimeBinding) -> None:
    reject_sensitive_fields(record)
    require(
        record["key"] == key
        and record["kind"] == "persona"
        and record["scenario"] == "chat"
        and record["archived"] is False
        and record["content"] == runtime.persona_text
        and record["content_sha256"] == runtime.persona_version,
        "assessment_persona_readback_mismatch",
    )


def bind_variant(
    base: CompleteArm, manager: ManagerBinding, *, by: datetime
) -> RuntimeBinding:
    reject_sensitive_fields(manager.model_dump(mode="json"))
    stock = base.run.runtime
    variant_updated = datetime.fromisoformat(manager.variant_readback["updated_at"])
    require(
        manager.baseline_report_sha256 == base.report_sha256
        and manager.parent_sha256 == stock.persona_version
        and variant_updated.utcoffset() is not None
        and base.finished_at <= manager.reviewed_at <= variant_updated <= by
        and [
            (item.attempt, item.capture_sha256, item.answer_request_id)
            for item in manager.inputs
        ]
        == [
            (row["attempt"], row["capture_sha256"], row["answer_request_id"])
            for row in base.rows
        ]
        and all(
            (item.preference_at_answer == "not_applicable")
            == (row["case_id"] == "q01-unrelated")
            for item, row in zip(manager.inputs, base.rows, strict=True)
        ),
        "variant_requires_review_of_all_ten_original_answer_inputs_before_authoring",
    )
    addition = manager.style_addition
    closing_tag = "</speaking_style>"
    require(
        addition == addition.strip()
        and addition.splitlines() == [addition]
        and len(addition) <= 400
        and not any(char in addition for char in "<>\x00")
        and stock.persona_text.count(closing_tag) == 1
        and not any(
            material in addition
            for case in base.run.cases
            for material in (case.prompt, *(seed.content for seed in case.history))
        ),
        "variant_must_be_one_speaking_style_addition_without_case_inputs",
    )
    text = stock.persona_text.replace(closing_tag, f"{addition}\n{closing_tag}")
    runtime = bind_assessment_persona(stock, text)
    require_persona_readback(manager.variant_readback, VARIANT_PERSONA, runtime)
    return runtime


def compare(original: Path, variant: Path, final_original: Path) -> dict:
    base = load_complete_arm(original, "original")
    changed = load_complete_arm(variant, "variant")
    manager, binding_sha = load_sealed(
        variant / "manager-binding.json", BINDING_KIND, ManagerBinding
    )
    expected = bind_variant(base, manager, by=changed.run.prepared_at)
    original_arm, variant_arm = base.run.assessment_arm, changed.run.assessment_arm
    require(
        original_arm.source == variant_arm.source
        and base.run.run_id != changed.run.run_id
        and base.run.evaluator_files_sha256 == changed.run.evaluator_files_sha256
        and changed.run.runtime == expected
        and variant_arm.baseline_report_sha256 == base.report_sha256
        and variant_arm.manager_binding_sha256 == binding_sha
        and base.environment_identity == changed.environment_identity
        and base.wire_controls_sha256 == changed.wire_controls_sha256
        and base.workspace == changed.workspace
        and base.sessions.isdisjoint(changed.sessions)
        and base.execution_ids.isdisjoint(changed.execution_ids),
        "assessment_arms_are_not_a_matched_comparison",
    )
    final = model_from_json(FinalOriginalReadback, read_json(final_original))
    require(
        final.activation_id == original_arm.source["activation_id"]
        and final.checked_at >= changed.finished_at,
        "missing_post_variant_original_readback",
    )
    require_persona_readback(final.persona, ORIGINAL_PERSONA, base.run.runtime)
    return {
        "character_review": "UNREVIEWED",
        "pairs": [
            {"prompt": case.prompt, "repeat": a["repeat"], "A": a, "B": b}
            for case, a, b in zip(
                (case for case in base.run.cases for _ in range(base.run.repeats)),
                base.rows,
                changed.rows,
                strict=True,
            )
        ],
        "reveal": {
            "A": {"persona_key": ORIGINAL_PERSONA, "report_sha256": base.report_sha256},
            "B": {
                "persona_key": VARIANT_PERSONA,
                "report_sha256": changed.report_sha256,
            },
            "style_addition": manager.style_addition,
            "manager_binding_sha256": binding_sha,
            "original_input_review": [
                item.model_dump(mode="json") for item in manager.inputs
            ],
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    baseline = commands.add_parser("validate-baseline")
    baseline.add_argument("original", type=Path)
    comparison = commands.add_parser("compare")
    comparison.add_argument("original", type=Path)
    comparison.add_argument("variant", type=Path)
    comparison.add_argument("--final-original", required=True, type=Path)
    args = parser.parse_args()
    if args.command == "validate-baseline":
        arm = load_complete_arm(args.original, "original")
        result = {
            "baseline_report_sha256": arm.report_sha256,
            "finished_at": arm.finished_at.isoformat(),
            "parent_key": ORIGINAL_PERSONA,
            "parent_sha256": arm.run.runtime.persona_version,
            "slots": arm.rows,
        }
    else:
        result = compare(args.original, args.variant, args.final_original)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
