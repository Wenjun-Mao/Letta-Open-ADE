"""A linked recovery cannot choose between replies or change experiment controls."""

import asyncio
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace

import pytest

from ..records import read_json, seal, write_new
from ..variant_recovery import dispatch
from ..variant_recovery.compare import paired
from ..variant_recovery.evidence import (
    EXCLUDED,
    check_declaration,
    check_dispatch,
    classify,
    missing_slots,
)
from ..variant_recovery.slot_proof import verify_wire


def slot(name, status):
    return {
        "attempt": name,
        "state": "not_run" if status is None else "captured_unreviewed",
        "execution_status": status,
        "error": EXCLUDED if status == "failed" else None,
        "mechanical_issues": ["incomplete_generation_input"]
        if status == "failed"
        else [],
    }


def test_keep_first_valid_without_reviewing_reply():
    rows = [slot("a", "completed"), slot("b", "failed"), slot("c", None)]
    rows[0].update(reply="Unsatisfactory", recall_payload={})
    selected = {"a": {"capture_sha256": "first"}}
    assert missing_slots(rows, selected) == [
        {"attempt": "b", "reason": EXCLUDED},
        {"attempt": "c", "reason": "not_run"},
    ]
    check_dispatch(rows, ["a", "b", "c"], anchor=True)
    check_dispatch(
        [slot("a", None), slot("b", "completed"), slot("c", "failed")],
        ["b", "c"],
        anchor=False,
    )


@pytest.mark.parametrize(
    "anchor,rows,expected",
    [
        (False, [slot("a", "completed"), slot("b", "completed")], ["b"]),
        (False, [slot("a", None), slot("b", None)], ["b"]),
        (True, [slot("a", None), slot("b", "failed")], ["a", "b"]),
        (True, [slot("a", "failed"), slot("b", "completed")], ["a", "b"]),
        (True, [slot("a", "completed"), slot("b", "completed")], ["a", "b"]),
    ],
)
def test_never_repeat_skip_or_reorder(anchor, rows, expected):
    with pytest.raises(ValueError):
        check_dispatch(rows, expected, anchor=anchor)


@pytest.mark.parametrize(
    "changes",
    [
        {"error": "other_failure"},
        {"execution_status": "completed"},
        {"state": "reviewed"},
        {"state": "incomplete"},
        {"mechanical_issues": []},
    ],
)
def test_only_privacy_exclusion_is_recoverable(changes):
    with pytest.raises(ValueError):
        classify({**slot("a", "failed"), **changes})


def test_controller_and_prior_seals_are_not_substitutable(tmp_path):
    declaration = {
        "members": [{"report": "one"}],
        "controller": "first",
        "missing": [
            {"attempt": "b", "reason": EXCLUDED},
            {"attempt": "c", "reason": "not_run"},
        ],
    }
    path = tmp_path / "recovery.json"
    write_new(path, seal("variant-recovery", declaration))
    check_declaration(tmp_path, declaration)
    for changed in (
        {"controller": "other"},
        {"members": [{"report": "two"}]},
        {"missing": declaration["missing"][::-1]},
    ):
        with pytest.raises(ValueError):
            check_declaration(tmp_path, {**declaration, **changed})
    data = read_json(path)
    data["payload"]["missing"] = []
    (tmp_path / "recovery.json").unlink()
    write_new(path, data)
    with pytest.raises(ValueError):
        check_declaration(tmp_path, data["payload"])


def test_fresh_identity_and_matched_wire_controls():
    from ..records import digest

    controls = {"model": "m", "stream": False}
    req = {
        "request_id": "abc",
        "input_complete": True,
        "body": {**controls, "messages": []},
    }
    history = SimpleNamespace(
        base=SimpleNamespace(wire_controls_sha256=digest(controls)), ids=set()
    )
    assert not verify_wire(history, req, excluded=False)
    with pytest.raises(ValueError):
        verify_wire(history, req, excluded=False)
    changed = deepcopy(req)
    changed["request_id"] = "other"
    changed["body"]["model"] = "another"
    with pytest.raises(ValueError):
        verify_wire(history, changed, excluded=False)
    private = {
        "request_id": "omitted",
        "input_complete": False,
        "limitation": "private_fields_excluded",
    }
    with pytest.raises(ValueError):
        verify_wire(history, private, excluded=False)
    private["request_id"] = "omitted-in-failure"
    assert verify_wire(history, private, excluded=True)


def test_no_partial_comparison():
    with pytest.raises(ValueError, match="incomplete_recovery"):
        paired(SimpleNamespace(missing=["one"]), None)


def test_only_one_claim_per_report(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "EVIDENCE", tmp_path)
    declaration = {"run_id": "first", "members": [{"report": "a" * 64}]}
    dispatch.claim(declaration)
    with pytest.raises(FileExistsError):
        dispatch.claim({**declaration, "run_id": "replacement"})
    with pytest.raises(ValueError):
        dispatch.owned("../elsewhere")


def test_no_call_in_replaced_workflow():
    with pytest.raises(ValueError, match="separate_read_only_controller"):
        asyncio.run(dispatch.dispatch("base", ["prior"], "out", "a" * 40))


def test_reserve_includes_traffic_and_quiescence():
    assert dispatch.window(7) >= 7 * 1230 + 240 + 60 + 120 + 1501


def test_collect_visits_only_missing_in_frozen_order(tmp_path, monkeypatch):
    from contextlib import nullcontext

    calls = []
    checks = []
    paths = []

    async def collect(**kw):
        kw["before_turn"]()
        calls.append((kw["case"].case_id, kw["repeat"]))
        assert kw["known_sessions"] == {"prior"}
        return SimpleNamespace(status="completed", error=None), []

    def start(root, case, repeat):
        paths.append((case, repeat))
        return root / f"{case}-{repeat}"

    async def defaults(*args, **kw):
        return {"frozen": True}

    monkeypatch.setattr(dispatch, "start_attempt", start)
    monkeypatch.setattr(dispatch, "run_product_slot", collect)
    monkeypatch.setattr(dispatch, "review_template", lambda path: {})
    monkeypatch.setattr(dispatch, "operator_client", lambda *a: nullcontext())
    monkeypatch.setattr(dispatch, "assessment_defaults", defaults)
    history = SimpleNamespace(
        missing=[{"attempt": "b-r002"}, {"attempt": "c-r001"}],
        selected={"a-r001": {}},
        sessions={"prior"},
        base=SimpleNamespace(
            environment_identity={"assessment_defaults": {"frozen": True}}
        ),
    )
    plan = SimpleNamespace(
        cases=[SimpleNamespace(case_id=c) for c in "abc"],
        repeats=2,
        runtime="declared",
        assessment_arm=SimpleNamespace(source={}),
    )

    def run():
        asyncio.run(
            dispatch.collect(
                tmp_path, plan, history, {"api": "", "router": ""}, checks.append
            )
        )

    run()
    assert calls == paths == [("b", 2), ("c", 1)]
    assert len(checks) == 5 and min(checks) > 1500
    history.missing.reverse()
    with pytest.raises(ValueError, match="undeclared_slot"):
        run()
    assert len(calls) == 2
    history.missing = [{"attempt": "a-r001"}]
    with pytest.raises(ValueError, match="undeclared_slot"):
        run()
    assert len(calls) == 2


def test_precheck_must_match_both_personas_and_recent_defaults():
    from ..records import utc_now
    from ..variant_recovery.evidence import History

    stock = {
        "key": "chat_linxiaotang",
        "kind": "persona",
        "scenario": "chat",
        "archived": False,
        "content": "stock",
        "content_sha256": "hash",
    }
    now = utc_now()
    run = SimpleNamespace(
        run_id="original",
        runtime=SimpleNamespace(persona_text="stock", persona_version="hash"),
        assessment_arm=SimpleNamespace(source={"activation_id": "activation"}),
    )
    base = SimpleNamespace(
        run=run,
        report_sha256="first",
        environment_identity={"assessment_defaults": {"a": 1}},
    )
    hist = History(
        base,
        SimpleNamespace(variant_readback={"key": "variant"}),
        "bound",
        run,
        set(),
        set(),
        members=[{"run_id": "anchor"}],
        missing=[{"attempt": "b"}],
        finished=now.timestamp() - 10,
    )
    guard = {
        "original": stock,
        "checked_at": now.isoformat(),
        "activation_id": "activation",
        "defaults": {"a": 1},
        "variant": {"key": "variant"},
    }
    assert hist.declaration("next", {}, guard, now)["missing"] == hist.missing
    for changes in (
        {"original": {**stock, "content": "other"}},
        {"variant": {"key": "other"}},
        {"defaults": {"a": 2}},
        {"activation_id": "foreign"},
        {"checked_at": (now - timedelta(minutes=1)).isoformat()},
    ):
        with pytest.raises(ValueError):
            hist.declaration("next", {}, {**guard, **changes}, now)
    with pytest.raises(ValueError):
        hist.declaration("next", {}, guard, now + timedelta(minutes=31))
    with pytest.raises(ValueError):
        hist.declaration("anchor", {}, guard, now)
    hist.missing = []
    with pytest.raises(ValueError):
        hist.declaration("next", {}, guard, now)
