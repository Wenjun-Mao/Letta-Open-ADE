"""Controlled checks of the live-only selection, review ordering, and reload barriers."""

import asyncio
from datetime import timedelta
import json
import shutil
from uuid import uuid4

import pytest

from . import assessment_arms as arms, live_runner
from .casebook import (
    FIXTURES,
    LIVE_CHOICE_IDS,
    LIVE_CHOICE_SUITE,
    ORIGINAL_PERSONA,
    VARIANT_PERSONA,
    actor_material,
    load_live_choice_suite,
    load_mandarin_choice_suite,
)
from .live_bindings import bind_assessment_persona, declared_runtime
from .models import AssessmentArm
from .records import read_json, seal, utc_now, write_new
from .report import write_report
from .runs import load_run, prepare_run, start_attempt

REVISION = "a" * 40
SOURCE = {
    "source_revision": REVISION,
    "source_fingerprint": "b" * 64,
    "source_dirty": "false",
    "activation_id": str(uuid4()),
}


def freeze(root, **changes):
    stock, _ = declared_runtime(REVISION)
    return prepare_run(
        root,
        **{
            "run_id": "controlled-original",
            "mode": "live_capture",
            "repeats": 2,
            "runtime": stock,
            "evaluator_revision": REVISION,
            "suite_name": LIVE_CHOICE_SUITE,
            "assessment_arm": AssessmentArm(
                role="original",
                persona_key=ORIGINAL_PERSONA,
                source=SOURCE,
                environment_sha256="d" * 64,
            ),
            **changes,
        },
    )


def test_exact_five_actors_without_judgments_or_assistant_seeds(tmp_path):
    suite = load_live_choice_suite()
    assert tuple(suite["cases"]) == LIVE_CHOICE_IDS
    actors = [actor_material(case) for case in suite["cases"].values()]
    assert actors[:3] == [
        actor_material(case) for case in load_mandarin_choice_suite()["cases"].values()
    ]
    assert actors[3]["history"] == actors[4]["history"] != actors[0]["history"]
    assert actors[3]["prompt"] != actors[4]["prompt"]
    for actor in actors:
        assert set(actor) == {
            "language",
            "history_kind",
            "source_scope",
            "target_scope",
            "history",
            "prompt",
        }
        assert [row["role"] for row in actor["history"]] == ["user"]
    fixtures = tmp_path / "fixtures"
    shutil.copytree(FIXTURES, fixtures)
    path = fixtures / (LIVE_CHOICE_SUITE + ".json")
    data = read_json(path)
    data["rubrics"]["decision"]["limits"].append("Changed rubric")
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="Frozen live"):
        load_live_choice_suite(fixtures)


@pytest.mark.parametrize(
    "changes",
    [
        {"mode": "offline_scripted"},
        {"case_ids": list(LIVE_CHOICE_IDS[:4])},
        {"case_ids": list(reversed(LIVE_CHOICE_IDS))},
        {"repeats": 1},
        {"assessment_arm": None},
    ],
)
def test_no_partial_or_substituted_schedule(tmp_path, changes):
    with pytest.raises(ValueError, match="whole frozen"):
        freeze(tmp_path / "run", **changes)
    assert not (tmp_path / "run").exists()


@pytest.mark.parametrize(
    "mutation", ["order", "arm", "persona", "revision", "mode", "other_suite"]
)
def test_resealed_wrong_arm_or_schedule_is_still_refused(tmp_path, mutation):
    path = tmp_path / "run"
    plan = freeze(path)
    assert load_run(path)[0] == plan
    payload = plan.model_dump(mode="json")
    if mutation == "order":
        payload["cases"].reverse()
    elif mutation == "arm":
        payload["assessment_arm"]["role"] = "variant"
    elif mutation == "persona":
        payload["runtime"]["persona_text"] += "not stock"
    elif mutation == "revision":
        payload["assessment_arm"]["source"]["source_revision"] = "f" * 40
    elif mutation == "mode":
        payload["mode"] = "offline_scripted"
    else:
        payload["suite_revision"] = "mandarin-choice-v1"
    (path / "run.json").write_text(json.dumps(seal("assessment-run", payload)))
    with pytest.raises(ValueError):
        load_run(path)


def test_refuse_incomplete_and_relabelled_arm_and_report_drift(tmp_path):
    runtime, _ = declared_runtime(REVISION)
    defaults = {"checked": True}
    env = seal(
        "product-environment-binding",
        {
            "source": SOURCE,
            "runtime": runtime.model_dump(mode="json"),
            "observed": {"assessment_defaults": defaults},
        },
    )
    write_new(tmp_path / "environment.json", env)
    run = freeze(
        tmp_path / "run",
        assessment_arm=AssessmentArm(
            role="original",
            persona_key=ORIGINAL_PERSONA,
            source=SOURCE,
            environment_sha256=env["sha256"],
        ),
    )
    start_attempt(tmp_path / "run", LIVE_CHOICE_IDS[0], 1)
    report = write_report(tmp_path / "run", tmp_path / "report")
    assert len(report["attempts"]) == 10
    write_new(
        tmp_path / "invocation.json",
        {
            "run_id": run.run_id,
            "source": SOURCE,
            "cases": list(LIVE_CHOICE_IDS),
            "repeats": 2,
            "arm": "original",
            "scope": LIVE_CHOICE_SUITE,
        },
    )
    write_new(
        tmp_path / "postflight.json",
        seal(
            "mandarin-live-v1-postflight",
            arms.Postflight(checked_at=utc_now(), defaults=defaults),
        ),
    )
    with pytest.raises(ValueError, match="wrong_live"):
        arms.load_complete_arm(tmp_path, "variant")
    with pytest.raises(ValueError, match="incomplete_assessment"):
        arms.load_complete_arm(tmp_path, "original")
    (tmp_path / "report/report.md").write_text("All ten passed")
    with pytest.raises(ValueError, match="report_drift"):
        arms.load_complete_arm(tmp_path, "original")


def controlled_pair(tmp_path):
    run = freeze(tmp_path / "run")
    stock = run.runtime
    now = utc_now()
    rows = [
        {
            "attempt": f"{case}-r{r:03d}",
            "case_id": case,
            "repeat": r,
            "capture_sha256": "d" * 64,
            "answer_request_id": str(uuid4()),
        }
        for case in LIVE_CHOICE_IDS
        for r in [1, 2]
    ]
    base = arms.CompleteArm(
        run,
        "c" * 64,
        rows,
        "workspace",
        {("subject", "first")},
        {("run", "first")},
        "e" * 64,
        {},
        now,
    )
    addition = "Controlled style addition."
    text = stock.persona_text.replace(
        "</speaking_style>", addition + "\n</speaking_style>"
    )
    variant = bind_assessment_persona(stock, text)
    manager = arms.ManagerBinding(
        schema_version=1,
        baseline_report_sha256=base.report_sha256,
        reviewed_at=now,
        reviewer="controlled",
        parent_key=ORIGINAL_PERSONA,
        parent_sha256=stock.persona_version,
        style_addition=addition,
        inputs=[
            arms.InputReview(
                attempt=row["attempt"],
                capture_sha256=row["capture_sha256"],
                answer_request_id=row["answer_request_id"],
                rationale="Controlled review only",
                preference_at_answer="not_applicable"
                if row["case_id"] == "q01-unrelated"
                else "absent",
            )
            for row in rows
        ],
        variant_readback={
            "key": VARIANT_PERSONA,
            "kind": "persona",
            "scenario": "chat",
            "archived": False,
            "updated_at": now.isoformat(),
            "content": text,
            "content_sha256": variant.persona_version,
        },
    )
    return base, manager, variant


@pytest.mark.parametrize(
    "change",
    [
        "before",
        "reordered",
        "different",
        "other_parent",
        "postdated",
        "stale",
        "case_text",
    ],
)
def test_style_freeze_follows_complete_input_review_and_exact_parent(tmp_path, change):
    base, manager, variant = controlled_pair(tmp_path)
    now = base.finished_at
    assert arms.bind_variant(base, manager, by=now) == variant
    if change == "before":
        manager.reviewed_at -= timedelta(seconds=1)
    elif change == "reordered":
        manager.inputs.reverse()
    elif change == "different":
        manager.inputs[0].answer_request_id = str(uuid4())
    elif change == "other_parent":
        manager.parent_sha256 = "0" * 64
    elif change == "postdated":
        manager.variant_readback["updated_at"] = (
            now + timedelta(seconds=1)
        ).isoformat()
    elif change == "case_text":
        manager.style_addition = base.run.cases[0].prompt
    else:
        manager.variant_readback["content"] = base.run.runtime.persona_text
    with pytest.raises(ValueError):
        arms.bind_variant(base, manager, by=now)


def test_no_dispatch_without_review_or_with_unexpected_inputs(tmp_path):
    for role, extra in [
        ("variant", {}),
        ("original", {"manager_binding": tmp_path}),
        ("variant", {"baseline_root": tmp_path}),
    ]:
        with pytest.raises(ValueError, match="both baseline and manager"):
            asyncio.run(
                live_runner.run_live(
                    tmp_path / "out",
                    activation_root=tmp_path,
                    run_id="test",
                    arm=role,
                    **extra,
                )
            )
    assert not (tmp_path / "out").exists()


def test_schedule_reserves_full_slot_count_and_checkpoint_time(tmp_path, monkeypatch):
    monkeypatch.setattr(
        live_runner.Lease, "load", lambda root: type("Fake", (), SOURCE)
    )
    for key, value in {
        "SOURCE_REVISION": REVISION,
        "SOURCE_FINGERPRINT": SOURCE["source_fingerprint"],
        "API_URL": "http://ade-api:8000",
        "ROUTER_URL": "http://model-router:8010",
        "HINDSIGHT_URL": "http://hindsight:8888",
    }.items():
        monkeypatch.setenv("ADE_INTEGRATION_" + key, value)

    class NoAdmission(Exception):
        pass

    def deny(root, lease, seconds):
        assert seconds > 10 * 1200 + 1500
        raise NoAdmission

    monkeypatch.setattr(live_runner, "require_admission", deny)
    with pytest.raises(NoAdmission):
        asyncio.run(
            live_runner.run_live(
                tmp_path / "out",
                activation_root=tmp_path,
                run_id="test",
                arm="original",
            )
        )
    assert not (tmp_path / "out").exists()


def test_no_cross_arm_scope_request_or_control_reuse(tmp_path, monkeypatch):
    base, manager, variant = controlled_pair(tmp_path)
    envelope = seal(arms.BINDING_KIND, manager)
    write_new(tmp_path / "manager-binding.json", envelope)
    plan = freeze(
        tmp_path / "changed",
        run_id="controlled-variant",
        runtime=variant,
        assessment_arm=AssessmentArm(
            role="variant",
            persona_key=VARIANT_PERSONA,
            source=SOURCE,
            environment_sha256="b" * 64,
            baseline_report_sha256=base.report_sha256,
            manager_binding_sha256=envelope["sha256"],
        ),
    )
    changed = arms.CompleteArm(
        plan,
        "e" * 64,
        base.rows,
        "workspace",
        {("subject", "second")},
        {("run", "second")},
        "e" * 64,
        {},
        utc_now(),
    )
    monkeypatch.setattr(
        arms,
        "load_complete_arm",
        lambda root, role: base if role == "original" else changed,
    )
    path = tmp_path / "final.json"
    stock = base.run.runtime
    write_new(
        path,
        {
            "activation_id": SOURCE["activation_id"],
            "checked_at": utc_now().isoformat(),
            "persona": {
                **manager.variant_readback,
                "key": ORIGINAL_PERSONA,
                "content": stock.persona_text,
                "content_sha256": stock.persona_version,
            },
        },
    )
    report = arms.compare(tmp_path, tmp_path, path)
    assert report["character_review"] == "UNREVIEWED" and len(report["pairs"]) == 10
    for field, value in [
        ("sessions", base.sessions),
        ("execution_ids", base.execution_ids),
        ("wire_controls_sha256", "0" * 64),
        ("workspace", "foreign"),
    ]:
        with monkeypatch.context() as scope:
            scope.setattr(changed, field, value)
            with pytest.raises(ValueError, match="matched_comparison"):
                arms.compare(tmp_path, tmp_path, path)
