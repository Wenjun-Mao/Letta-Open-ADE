"""Browser faults are bound to a lease, a request and an observed conversation."""

import io
from unittest.mock import Mock
from uuid import uuid4

import pytest

from . import browser_host as host


def test_paginated_run_readback_checks_identity():
    request = {"run_id": str(uuid4()), "conversation_id": str(uuid4())}
    run = {"id": request["run_id"], "conversation_id": request["conversation_id"]}
    state = {"id": run["conversation_id"], "messages_truncated": False}
    events = [{"run_id": run["id"], "sequence": seq} for seq in range(1, 102)]
    reader = Mock()
    reader.get.side_effect = [
        run,
        state,
        {"items": events[:100]},
        {"items": events[100:]},
    ]
    assert host.saved_run(reader, request) == {
        "run": run,
        "state": state,
        "events": events,
    }
    assert reader.get.call_args.args[1].endswith("after_sequence=100")

    reader.get.side_effect = [{**run, "conversation_id": str(uuid4())}]
    with pytest.raises(ValueError, match="run_identity"):
        host.saved_run(reader, request)
    reader.get.side_effect = [run, {**state, "messages_truncated": True}]
    with pytest.raises(ValueError, match="transcript_incomplete"):
        host.saved_run(reader, request)
    reader.get.side_effect = [run, state, {"items": events[:2] * 2}]
    with pytest.raises(ValueError, match="event_identity"):
        host.saved_run(reader, request)


@pytest.fixture
def controller(tmp_path):
    values = dict.fromkeys(
        [
            "INTEGRATION_ADE_OPERATOR_KEY",
            "INTEGRATION_HINDSIGHT_KEY",
            "INTEGRATION_ROUTER_KEY",
            "INTEGRATION_FAULT_KEY",
            "INTEGRATION_SOURCE_FINGERPRINT",
        ],
        "test-only",
    )
    return host.BrowserControls(Mock(), tmp_path, values)


def test_disconnect_restores_native_and_refuses_second_fault(controller, monkeypatch):
    monkeypatch.setattr(host.select, "select", lambda *_: ([1], [], []))
    stream = io.StringIO('{"action":"stop-native"}\n')
    controller.serve(stream)
    controller.owned.perform.assert_called_once_with("stop-native")
    controller.owned.restore.assert_called_once()
    with pytest.raises(ValueError, match="overlapping"):
        controller.perform("hold", {"conversation_id": str(uuid4())})


def test_failed_restore_stops_only_owned_lease(controller, monkeypatch):
    monkeypatch.setattr(host.select, "select", lambda *_: ([], [], []))
    stop = Mock()
    monkeypatch.setattr(host, "stop_owned", stop)
    controller.owned.restore.side_effect = RuntimeError("lost_container")
    with pytest.raises(RuntimeError, match="lost_container"):
        controller.serve(io.StringIO())
    stop.assert_called_once_with(
        controller.owned.lease,
        docker=controller.owned.docker,
        root=controller.owned.root,
        reason="browser_fault_cleanup_failed",
    )


def test_hold_is_bounded_and_owned(controller):
    controller.rule = Mock(side_effect=lambda path="", body=None: body)
    conversation = str(uuid4())
    hold = controller.perform("hold", {"conversation_id": conversation})
    plan = controller.rule.call_args.kwargs["body"]
    assert plan["conversation_id"] == conversation and plan["hold_seconds"] == 75
    assert plan["target"] == "router_chat" and plan["mode"] == "hold_before_send"
    with pytest.raises(ValueError, match="unknown_browser_hold"):
        controller.perform("release", {"hold_id": str(uuid4())})
    with pytest.raises(ValueError, match="unknown_browser_control"):
        controller.perform("restart-runtime", {})
    controller.rule.side_effect = [
        {"matched": True, "released": False},
        {"released": True},
    ]
    assert controller.perform("wait-held", hold)["ok"]
    assert controller.perform("release", hold)["ok"]
    assert not controller.holds


def test_admission_binds_clean_build_and_polls_worker_503(controller, monkeypatch):
    controller.owned.lease.activation_id = "only-this"
    controller.owned.lease.source_revision = "approved"
    monkeypatch.setattr(host.time, "sleep", lambda seconds: None)
    ready = {
        "source_revision": "approved",
        "source_fingerprint": "test-only",
        "compatibility_fingerprint": "compatible",
        "source_dirty": False,
        "worker_ready": True,
    }
    controller.reads.get = Mock(
        side_effect=[
            {"unavailable_http_status": 503},
            ready,
            {**ready, "source_dirty": True},
        ]
    )
    with pytest.raises(ValueError, match="foreign_browser_activation"):
        controller.perform("admit", {"activation_id": "other"})
    assert (
        controller.perform("admit", {"activation_id": "only-this"})["source_revision"]
        == "approved"
    )
    assert controller.reads.get.call_args.kwargs["allowed_statuses"] == (200, 503)
    with pytest.raises(ValueError, match="wrong_browser_worker_build"):
        controller.perform("admit", {"activation_id": "only-this"})
    controller.owned.perform.assert_not_called()


def test_failed_observer_does_not_release_a_paid_hold(controller, monkeypatch):
    monkeypatch.setattr(host.select, "select", lambda *_: ([1], [], []))
    controller.holds = {"unreleased": "chat"}
    controller.rule = Mock()
    controller.serve(io.StringIO())
    controller.rule.assert_not_called()
    assert (controller.output / "holds-left-to-expire.json").exists()
