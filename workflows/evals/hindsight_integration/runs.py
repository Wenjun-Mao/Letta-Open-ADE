"""Freeze plans and journal attempts before accepting local capture artifacts."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from uuid import UUID

from agent_runtime_eval_contracts.qualification import policy_bundle_hash

from .casebook import (
    LIVE_CHOICE_IDS,
    LIVE_CHOICE_REPEATS,
    LIVE_CHOICE_SUITE,
    MANDARIN_CHOICE_IDS,
    MANDARIN_CHOICE_SUITE,
    ORIGINAL_PERSONA,
    PROJECT_ROOT,
    VARIANT_PERSONA,
    WORKFLOW_ROOT,
    load_live_choice_suite,
    load_mandarin_choice_suite,
    load_suite,
)
from .checks import mechanical_issues, reject_sensitive_fields
from .models import (
    AssessmentArm,
    Attempt,
    Capture,
    Case,
    Mode,
    Observation,
    Run,
    RuntimeBinding,
)
from .records import digest, load_sealed, seal, utc_now, write_new


def prepare_run(
    root: Path,
    *,
    run_id: str,
    mode: Mode,
    runtime: RuntimeBinding,
    repeats: int = 1,
    case_ids: list[str] | None = None,
    evaluator_revision: str | None = None,
    suite_name: str | None = None,
    assessment_arm: AssessmentArm | None = None,
) -> Run:
    if suite_name is None:
        suite = load_suite()
    elif suite_name == MANDARIN_CHOICE_SUITE:
        if mode != "offline_scripted":
            raise ValueError(
                "Mandarin choice suite only supports offline scripted evidence"
            )
        if case_ids is not None and case_ids != list(MANDARIN_CHOICE_IDS):
            raise ValueError(
                "Mandarin choice suite requires all three cases in frozen order"
            )
        if repeats != 2:
            raise ValueError("Mandarin choice suite requires two repeats per case")
        suite = load_mandarin_choice_suite()
    elif suite_name == LIVE_CHOICE_SUITE:
        if (
            mode != "live_capture"
            or assessment_arm is None
            or repeats != LIVE_CHOICE_REPEATS
            or (case_ids is not None and case_ids != list(LIVE_CHOICE_IDS))
        ):
            raise ValueError("Live Mandarin choice requires one whole frozen live arm")
        suite = load_live_choice_suite()
    else:
        raise ValueError(f"Unknown assessment suite: {suite_name}")
    selected = list(suite["cases"]) if case_ids is None else case_ids
    if (
        not selected
        or len(set(selected)) != len(selected)
        or set(selected) - set(suite["cases"])
    ):
        raise ValueError("Select unique, known case IDs")
    if (
        suite_name != LIVE_CHOICE_SUITE
        and runtime.persona_text != suite["persona"]["content"]
    ):
        raise ValueError(
            "Runtime persona differs from the frozen starter persona; review a new suite"
        )
    reject_sensitive_fields(runtime.model_dump(mode="json"))
    if evaluator_revision is None:
        evaluator_revision = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=PROJECT_ROOT, text=True
        ).strip()
    if not re.fullmatch(r"[0-9a-f]{40}", evaluator_revision):
        raise ValueError("An exact evaluator source revision is required")
    files = [
        str(path.relative_to(WORKFLOW_ROOT))
        for path in sorted(WORKFLOW_ROOT.rglob("*"))
        if path.is_file()
        and "outputs" not in path.parts
        and "__pycache__" not in path.parts
        and path.suffix in {".py", ".json", ".md"}
    ]
    run = Run(
        run_id=run_id,
        mode=mode,
        prepared_at=utc_now(),
        suite_revision=suite["revision"],
        suite_sha256=suite["sha256"],
        repeats=repeats,
        runtime=runtime,
        evaluator_revision=evaluator_revision,
        evaluator_files_sha256=policy_bundle_hash(WORKFLOW_ROOT, files).removeprefix(
            "sha256:"
        ),
        cases=[suite["cases"][case_id] for case_id in selected],
        assessment_arm=assessment_arm,
    )
    validate_assessment_run(run)
    root.mkdir(parents=True, exist_ok=False)
    write_new(root / "run.json", seal("assessment-run", run))
    return run


def load_run(root: Path) -> tuple[Run, str]:
    run, sha256 = load_sealed(root / "run.json", "assessment-run", Run)
    validate_assessment_run(run)
    return run, sha256


def validate_assessment_run(run: Run) -> None:
    arm = run.assessment_arm
    if run.suite_revision != LIVE_CHOICE_SUITE:
        if arm is not None:
            raise ValueError("An assessment arm cannot change the historical suites")
        return
    suite = load_live_choice_suite()
    if (
        arm is None
        or run.mode != "live_capture"
        or run.suite_sha256 != suite["sha256"]
        or run.repeats != LIVE_CHOICE_REPEATS
        or run.cases != list(suite["cases"].values())
    ):
        raise ValueError("Changed or incomplete frozen live arm")
    from .live_bindings import bind_assessment_persona, declared_runtime

    source = arm.source
    if (
        set(source)
        != {"activation_id", "source_revision", "source_fingerprint", "source_dirty"}
        or source["source_dirty"] != "false"
        or source["source_revision"] != run.evaluator_revision
        or not re.fullmatch(r"[0-9a-f]{40}", run.evaluator_revision)
        or not re.fullmatch(r"[0-9a-f]{64}", source["source_fingerprint"])
        or str(UUID(source["activation_id"])) != source["activation_id"]
    ):
        raise ValueError("Live arm requires the exact clean activation source")
    stock, _ = declared_runtime(run.evaluator_revision)
    if arm.role == "original":
        valid = (
            arm.persona_key == ORIGINAL_PERSONA
            and arm.baseline_report_sha256 is None
            and arm.manager_binding_sha256 is None
            and run.runtime == stock
        )
    else:
        valid = (
            arm.persona_key == VARIANT_PERSONA
            and arm.baseline_report_sha256 is not None
            and arm.manager_binding_sha256 is not None
            and run.runtime.persona_text != stock.persona_text
            and run.runtime == bind_assessment_persona(stock, run.runtime.persona_text)
        )
    if not valid:
        raise ValueError("Runtime does not match its declared assessment arm")


def case_for(run: Run, case_id: str) -> Case:
    for case in run.cases:
        if case.case_id == case_id:
            return case
    raise ValueError("Case is not in this frozen run")


def attempt_path(root: Path, case_id: str, repeat: int) -> Path:
    run, _ = load_run(root)
    case_for(run, case_id)
    if type(repeat) is not int or not 1 <= repeat <= run.repeats:
        raise ValueError("Repeat is outside the frozen run schedule")
    return root / "attempts" / f"{case_id}-r{repeat:03d}"


def start_attempt(root: Path, case_id: str, repeat: int) -> Path:
    run, run_hash = load_run(root)
    case = case_for(run, case_id)
    path = attempt_path(root, case_id, repeat)
    attempt = Attempt(
        run_sha256=run_hash,
        case_sha256=digest(case),
        case_id=case_id,
        repeat=repeat,
        started_at=utc_now(),
    )
    path.mkdir(parents=True, exist_ok=False)
    write_new(path / "attempt.json", seal("assessment-attempt", attempt))
    return path


def load_attempt(path: Path) -> tuple[Run, Case, Attempt, str]:
    root = path.parent.parent
    run, run_hash = load_run(root)
    attempt, attempt_hash = load_sealed(
        path / "attempt.json", "assessment-attempt", Attempt
    )
    case = case_for(run, attempt.case_id)
    if attempt.run_sha256 != run_hash or attempt.case_sha256 != digest(case):
        raise ValueError("Attempt belongs to a changed/different run or case")
    if path != attempt_path(root, attempt.case_id, attempt.repeat):
        raise ValueError("Attempt path does not match its frozen schedule")
    if attempt.started_at < run.prepared_at:
        raise ValueError("Attempt predates the frozen run")
    return run, case, attempt, attempt_hash


def record_capture(path: Path, observation: Observation) -> list[str]:
    run, case, attempt, attempt_hash = load_attempt(path)
    if observation.mode != run.mode:
        raise ValueError("Scripted and live evidence cannot be relabeled or mixed")
    reject_sensitive_fields(observation.model_dump(mode="json"))
    from .live_provenance import validate_product_provenance

    validate_product_provenance(path, run, case, attempt, observation)
    capture = Capture(
        attempt_sha256=attempt_hash,
        captured_at=utc_now(),
        observation=observation,
    )
    # Keep structurally representable failures, including bad scope and incomplete
    # captures. Their issues are reported, never discarded to improve a score.
    write_new(path / "capture.json", seal("assessment-capture", capture))
    return mechanical_issues(run, case, attempt, capture)


def load_capture(path: Path) -> tuple[Run, Case, Attempt, Capture, str, list[str]]:
    run, case, attempt, attempt_hash = load_attempt(path)
    capture, capture_hash = load_sealed(
        path / "capture.json", "assessment-capture", Capture
    )
    if capture.attempt_sha256 != attempt_hash or capture.observation.mode != run.mode:
        raise ValueError("Capture belongs to a different attempt or evidence mode")
    reject_sensitive_fields(capture.model_dump(mode="json"))
    from .live_provenance import validate_product_provenance

    validate_product_provenance(path, run, case, attempt, capture.observation)
    return (
        run,
        case,
        attempt,
        capture,
        capture_hash,
        mechanical_issues(run, case, attempt, capture),
    )
