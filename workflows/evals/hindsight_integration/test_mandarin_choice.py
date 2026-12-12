"""Exercise the opt-in contrast from tracked fixtures through sealed artifacts."""

import hashlib
import json
import shutil
import socket

import pytest

from .casebook import (
    FIXTURES,
    MANDARIN_CHOICE_IDS,
    MANDARIN_CHOICE_SUITE,
    actor_material,
    build_lock,
    load_mandarin_choice_suite,
    load_suite,
)
from .models import LENSES
from .offline import scripted_runtime
from .records import digest, read_json
from .runs import load_capture, load_run, prepare_run
from .test_cli import invoke

STARTER_SHA256 = "3f81e01ea2c3a94962a2455fed2f90941e880e0fe37fce6a62da797b36341593"


def test_mandarin_choice_uses_exact_controls_and_varies_only_current_request():
    starter = load_suite()
    contrast = load_mandarin_choice_suite()
    lock = read_json(FIXTURES / f"{MANDARIN_CHOICE_SUITE}.lock.json")
    assert starter["sha256"] == lock["starter_sha256"] == STARTER_SHA256
    assert (len(starter["cases"]), len(starter["calibration"])) == (12, 15)
    assert contrast["sha256"] == lock["sha256"] != starter["sha256"]
    assert tuple(contrast["cases"]) == MANDARIN_CHOICE_IDS
    relevant, options, unrelated = (
        actor_material(case) for case in contrast["cases"].values()
    )
    for case_id in ("q01-relevant", "q01-unrelated"):
        assert contrast["cases"][case_id] == starter["cases"][case_id]
    assert contrast["persona"] == starter["persona"]
    opening = "今天忙了一整天，刚走到茶店门口，"
    assert relevant.pop("prompt") == opening + "实在不想再做选择了。你替我挑一杯吧。"
    assert options.pop("prompt") == opening + "想自己选。你给我两个不同的选择吧。"
    assert (
        unrelated.pop("prompt")
        == "房东问我明天下午三点能不能让师傅来修水龙头，我那个时间在家。帮我写一句简短的回复吧。"
    )
    assert relevant == options == unrelated


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("new-bytes", "Frozen Mandarin choice suite changed"),
        ("starter-relocked", "Frozen Mandarin choice suite changed"),
        ("order-resealed", "Frozen Mandarin choice suite changed"),
        ("missing-id", "requires its exact three case IDs"),
    ],
)
def test_mandarin_choice_refuses_fixture_drift(tmp_path, mutation, message):
    fixtures = tmp_path / "fixtures"
    shutil.copytree(FIXTURES, fixtures)
    fixture = fixtures / f"{MANDARIN_CHOICE_SUITE}.json"
    lock_path = fixtures / f"{MANDARIN_CHOICE_SUITE}.lock.json"
    if mutation == "new-bytes":
        fixture.write_bytes(fixture.read_bytes() + b"\n")
    elif mutation == "starter-relocked":
        starter_case = fixtures / "q01.json"
        starter_case.write_bytes(starter_case.read_bytes() + b"\n")
        (fixtures / "lock.json").write_text(json.dumps(build_lock(fixtures)))
        assert load_suite(fixtures)["sha256"] != STARTER_SHA256
    else:
        lock = read_json(lock_path)
        if mutation == "order-resealed":
            lock["case_ids"].reverse()
        else:
            raw = read_json(fixture)
            raw["case"]["case_id"] = "q01-other-options"
            fixture.write_text(json.dumps(raw))
            lock["fixture_sha256"] = hashlib.sha256(fixture.read_bytes()).hexdigest()
        del lock["sha256"]
        lock["sha256"] = digest(lock)
        lock_path.write_text(json.dumps(lock))
    with pytest.raises(ValueError, match=message):
        load_mandarin_choice_suite(fixtures)


@pytest.mark.parametrize(
    ("mode", "cases", "repeats", "name", "message"),
    [
        ("live_capture", None, 2, MANDARIN_CHOICE_SUITE, "only supports offline"),
        (
            "offline_scripted",
            ["q01-two-options"],
            2,
            MANDARIN_CHOICE_SUITE,
            "all three",
        ),
        ("offline_scripted", [], 2, MANDARIN_CHOICE_SUITE, "all three"),
        (
            "offline_scripted",
            list(reversed(MANDARIN_CHOICE_IDS)),
            2,
            MANDARIN_CHOICE_SUITE,
            "frozen order",
        ),
        ("offline_scripted", None, 1, MANDARIN_CHOICE_SUITE, "two repeats"),
        ("offline_scripted", ["q01-two-options"], 2, None, "known case IDs"),
        (
            "offline_scripted",
            None,
            2,
            "mandarin-choice-unknown",
            "Unknown assessment suite",
        ),
    ],
)
def test_prepare_refuses_live_or_partial_contrast(
    tmp_path, mode, cases, repeats, name, message
):
    root = tmp_path / "refused"
    runtime = scripted_runtime()
    if mode == "live_capture":
        runtime.memory_implementation = "hindsight"
    with pytest.raises(ValueError, match=message):
        prepare_run(
            root,
            run_id="test-refusal",
            mode=mode,
            runtime=runtime,
            case_ids=cases,
            repeats=repeats,
            suite_name=name,
        )
    assert not root.exists()


def test_mandarin_choice_cli_completes_six_isolated_slots(
    monkeypatch, tmp_path, capsys
):
    def no_network(*args, **kwargs):
        raise AssertionError("Mandarin choice rehearsal must never use the network")

    for name in ("create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, name, no_network)
    for name in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(socket.socket, name, no_network)

    root = tmp_path / "rehearsal"
    assert (
        invoke(monkeypatch, "dry-run", "--suite", MANDARIN_CHOICE_SUITE, "--out", root)
        == 0
    )
    assert json.loads(capsys.readouterr().out)["planned_attempts"] == 6
    run, run_hash = load_run(root)
    suite = load_mandarin_choice_suite()
    report = read_json(root / "report" / "report.json")["payload"]
    assert report["mode"] == run.mode == "offline_scripted"
    assert report["suite_sha256"] == run.suite_sha256 == suite["sha256"]
    assert report["run_sha256"] == run_hash
    assert tuple(case.case_id for case in run.cases) == MANDARIN_CHOICE_IDS
    assert set(path.name for path in (root / "attempts").iterdir()) == {
        f"{case_id}-r{repeat:03d}"
        for case_id in MANDARIN_CHOICE_IDS
        for repeat in (1, 2)
    }
    assert len(report["attempts"]) == 6
    assert (root / "report" / "report.md").is_file()
    scopes, conversations, requests = set(), set(), set()
    examples = list(suite["calibration"].values())
    for row, example in zip(report["attempts"], examples, strict=True):
        path = root / "attempts" / row["attempt"]
        _, case, attempt, capture, capture_hash, issues = load_capture(path)
        actor = read_json(path / "actor-input.json")
        expected_actor = {
            "language": case.language,
            "source_scope": case.source_scope.model_dump(),
            "target_scope": case.target_scope.model_dump(),
            "history_kind": "user_dialogue",
            "history": [
                {
                    "fixture_id": "u1",
                    "role": "user",
                    "content": "我平时买茶，最常点的就是无糖乌龙。",
                }
            ],
            "prompt": case.prompt,
        }
        assert actor == expected_actor
        assert example.case_id == row["case_id"] == attempt.case_id
        assert row["capture_sha256"] == capture_hash
        assert row["state"] == "reviewed"
        assert row["review_kind"] == "scripted_example"
        assert row["mechanical_issues"] == issues == []
        assert set(row["judgments"]) == set(LENSES)
        assert row["judgments"] == {
            lens: judgment.model_dump() for lens, judgment in example.judgments.items()
        }
        observation = capture.observation
        assert observation.status == row["execution_status"] == "completed"
        assert observation.source_scope == observation.target_scope
        assert observation.reply == row["reply"] == example.reply
        assert observation.recall_payload == {
            "scripted": True,
            "sources": actor["history"],
        }
        (request,) = observation.requests
        assert request.body["messages"] == [
            {
                "role": "system",
                "content": run.runtime.system_prompt
                + "\n"
                + suite["persona"]["content"],
            },
            {"role": "user", "content": actor["prompt"]},
        ]
        scopes.add(digest(observation.source_scope))
        conversations.update(
            [observation.source_conversation_id, observation.probe_conversation_id]
        )
        requests.add(request.request_id)
    assert len(scopes) == len(requests) == 6
    assert len(conversations) == 12

    reloaded = tmp_path / "reloaded-report"
    assert invoke(monkeypatch, "report", "--run", root, "--out", reloaded) == 0
    assert read_json(reloaded / "report.json") == read_json(
        root / "report" / "report.json"
    )
