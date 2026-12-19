"""Reference-only recovery for a variant interrupted by protected tool inputs.

Run the controller outside the product image's workflow tree. Its imports must
resolve to the admitted kit, not a replacement evaluator.
"""

from dataclasses import dataclass, field
from datetime import datetime
import hashlib
from pathlib import Path
import re

from workflows.evals.hindsight_integration.assessment_arms import (
    BINDING_KIND,
    CompleteArm,
    Environment,
    ManagerBinding,
    Postflight,
    bind_variant,
    load_complete_arm,
    require_persona_readback,
    ORIGINAL_PERSONA,
)
from workflows.evals.hindsight_integration.checkpoint_evidence import sealed_evidence
from workflows.evals.hindsight_integration.checks import reject_sensitive_fields
from workflows.evals.hindsight_integration.live_artifacts import verify_arm_traffic
from workflows.evals.hindsight_integration.live_bindings import (
    assessment_environment_identity,
)
from workflows.evals.hindsight_integration.models import Run
from workflows.evals.hindsight_integration.records import (
    digest,
    load_sealed,
    read_json,
    seal,
)
from workflows.evals.hindsight_integration.report import build_report, report_markdown
from workflows.evals.hindsight_integration.runs import load_run
from workflows.evals.hindsight_integration.wire_capture import require

from .slot_proof import EXCLUDED, inspect_slot


STOP = "ValueError:mechanically_invalid_assessment_slot_start_a_fresh_full_arm"
MAX_SUPPLEMENTS = 2


def classify(row):
    if row["state"] == "not_run":
        return "not_run"
    require(row["state"] == "captured_unreviewed", "unexpected_review_or_interruption")
    if (
        row["execution_status"] == "completed"
        and not row["mechanical_issues"]
        and row["error"] is None
    ):
        return "valid"
    require(
        row["execution_status"] == "failed"
        and row["error"] == EXCLUDED
        and "incomplete_generation_input" in row["mechanical_issues"],
        "not_a_protected_input_exclusion",
    )
    return EXCLUDED


def missing_slots(rows, selected):
    return [
        {"attempt": row["attempt"], "reason": classify(row)}
        for row in rows
        if row["attempt"] not in selected
    ]


def check_dispatch(rows, expected, *, anchor):
    actual = [r for r in rows if classify(r) != "not_run"]
    if anchor:
        require(
            bool(actual)
            and classify(actual[-1]) == EXCLUDED
            and all(classify(r) == "valid" for r in actual[:-1]),
            "not_an_interrupted_variant",
        )
        expected = expected[: len(actual)]
    require(
        bool(expected) and [r["attempt"] for r in actual] == expected,
        "unexpected_dispatch_or_repeat",
    )


def check_declaration(root, declaration):
    require(
        read_json(root / "recovery.json") == seal("variant-recovery", declaration),
        "changed_recovery_declaration",
    )


def controller_identity(revision):
    require(re.fullmatch(r"[a-f0-9]{40}", revision), "invalid_controller_revision")
    return {
        "revision": revision,
        "files": {
            name: hashlib.sha256(
                Path(__file__).with_name(name).read_bytes()
            ).hexdigest()
            for name in ("evidence.py", "dispatch.py", "slot_proof.py", "compare.py")
        },
    }


@dataclass
class History:
    base: CompleteArm
    manager: ManagerBinding
    manager_sha: str
    anchor: Run
    sessions: set
    ids: set
    members: list = field(default_factory=list)
    selected: dict = field(default_factory=dict)
    missing: list = field(default_factory=list)
    finished: float = 0

    def declaration(self, run_id, controller, guard, before):
        require(
            self.missing and len(self.members) <= MAX_SUPPLEMENTS,
            "no_recovery_remaining",
        )
        require(
            run_id not in {self.base.run.run_id, *(r["run_id"] for r in self.members)},
            "recovery_run_id_reused",
        )
        reject_sensitive_fields(guard)
        require_persona_readback(
            guard["original"], ORIGINAL_PERSONA, self.base.run.runtime
        )
        checked = datetime.fromisoformat(guard["checked_at"])
        require(
            guard["activation_id"] == self.anchor.assessment_arm.source["activation_id"]
            and guard["variant"] == self.manager.variant_readback
            and guard["defaults"]
            == self.base.environment_identity["assessment_defaults"]
            and checked.utcoffset() is not None
            and self.finished <= checked.timestamp() <= before.timestamp()
            and before.timestamp() - checked.timestamp() <= 1800,
            "stale_or_changed_pre_recovery_readback",
        )
        return {
            "run_id": run_id,
            "baseline": self.base.report_sha256,
            "manager": self.manager_sha,
            "members": list(self.members),
            "precheck": digest(guard),
            "missing": self.missing,
            "controller": controller,
        }


def verify_plan(history, run):
    arm = run.assessment_arm
    require(
        arm is not None
        and arm.role == "variant"
        and arm.source == history.base.run.assessment_arm.source
        and run.evaluator_files_sha256 == history.base.run.evaluator_files_sha256
        and run.run_id != history.base.run.run_id
        and arm.manager_binding_sha256 == history.manager_sha
        and arm.baseline_report_sha256 == history.base.report_sha256
        and run.runtime
        == bind_variant(history.base, history.manager, by=run.prepared_at),
        "incompatible_recovery_plan",
    )


def add_member(history, root, controller):
    run, run_sha = load_run(root / "run")
    verify_plan(history, run)
    arm = run.assessment_arm
    require(
        root.name == run.run_id
        and root.resolve() == root
        and read_json(root / "manager-binding.json")
        == seal(BINDING_KIND, history.manager)
        and read_json(root / "invocation.json") == invocation(run)
        and run.prepared_at.timestamp() >= history.finished,
        "recovery_invocation_mismatch",
    )
    env, env_sha = load_sealed(
        root / "environment.json", "product-environment-binding", Environment
    )
    reject_sensitive_fields(env.model_dump(mode="json"))
    require(
        arm.environment_sha256 == env_sha
        and env.runtime == run.runtime
        and env.source == arm.source
        and assessment_environment_identity(env.observed)
        == history.base.environment_identity,
        "recovery_environment_changed",
    )
    report = build_report(root / "run")
    payload = seal("assessment-report", report)
    require(
        read_json(root / "report/report.json") == payload
        and (root / "report/report.md").read_bytes()
        == report_markdown(report).encode(),
        "recovery_report_drift",
    )
    rows = report["attempts"]
    anchor = not history.members
    if anchor:
        failure = read_json(root / "failure.json")
        require(
            failure["error"] == STOP
            and not (root / "recovery.json").exists()
            and not (root / "postflight.json").exists(),
            "not_a_failed_full_schedule",
        )
        end = failure["time"]
        expected = [r["attempt"] for r in history.base.rows]
    else:
        guard = read_json(root / "pre-recovery.json")
        check_declaration(
            root, history.declaration(run.run_id, controller, guard, run.prepared_at)
        )
        post, _ = load_sealed(
            root / "postflight.json", "mandarin-live-v1-postflight", Postflight
        )
        require(
            post.defaults == env.observed["assessment_defaults"]
            and not (root / "failure.json").exists(),
            "recovery_postflight_failed",
        )
        end = post.checked_at.timestamp()
        expected = [r["attempt"] for r in history.missing]
    check_dispatch(rows, expected, anchor=anchor)
    previous = run.prepared_at.timestamp()
    wires = {}
    for row in rows:
        if classify(row) != "not_run":
            previous = inspect_slot(history, root, row, wires, run, previous, end)
    verify_arm_traffic(root, wires)
    traffic, traffic_sha = sealed_evidence(
        root / "traffic/snapshot.json", "product-traffic-snapshot"
    )
    require(
        end <= traffic["started_at"] <= traffic["finished_at"],
        "traffic_predates_execution",
    )
    history.finished = traffic["finished_at"]
    history.members.append(
        {
            "run_id": run.run_id,
            "plan": run_sha,
            "report": payload["sha256"],
            "traffic": traffic_sha,
            "ended": end,
        }
    )
    history.missing = missing_slots(rows, history.selected)


def invocation(run):
    return {
        "arm": "variant",
        "cases": [case.case_id for case in run.cases],
        "character_review": "UNREVIEWED",
        "repeats": run.repeats,
        "run_id": run.run_id,
        "scope": run.suite_revision,
        "slot_timeout_seconds": 1200,
        "source": run.assessment_arm.source,
    }


def load_history(original, roots, controller):
    require(
        1 <= len(roots) <= MAX_SUPPLEMENTS + 1, "missing_or_excess_variant_invocations"
    )
    base = load_complete_arm(original, "original")
    manager, sha = load_sealed(
        roots[0] / "manager-binding.json", BINDING_KIND, ManagerBinding
    )
    anchor, _ = load_run(roots[0] / "run")
    history = History(
        base, manager, sha, anchor, set(base.sessions), set(base.execution_ids)
    )
    for root in roots:
        add_member(history, root, controller)
    return history
