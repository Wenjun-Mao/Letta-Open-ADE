"""The browser proof has no path to resend a user message or a saved-input Retry."""

import asyncio
from copy import deepcopy
import json
from uuid import uuid4

import pytest

from . import browser_proof as proof


def test_paused_run_requires_a_new_lookup_in_the_original_bank():
    def lookup(kind, bank="scope"):
        return {
            "type": "memory_lookup." + kind,
            "value": {"bank_id": bank, "phase": "automatic"},
        }

    original = {
        "saved_attempts": [
            {"id": "a", "attempt_number": 1},
            {"id": "b", "attempt_number": 2},
        ],
        "observations": [
            {"attempt_id": "a", "records": [lookup("started"), lookup("failed")]},
            {"attempt_id": "b", "records": [lookup("started"), lookup("completed")]},
        ],
    }
    proof.verify_lookup(original)
    for error in ["different", "dispatched", "duplicate", "no_start"]:
        changed = deepcopy(original)
        attempt, retry = changed["observations"]
        if error == "different":
            retry["records"][1] = lookup("completed", "other")
        if error == "dispatched":
            attempt["records"].append(
                {
                    "type": "model_request.started",
                    "value": {"operation": "conversation"},
                }
            )
        if error == "duplicate":
            changed["observations"].append(retry)
        if error == "no_start":
            retry["records"].pop(0)
        with pytest.raises(ValueError):
            proof.verify_lookup(changed)


@pytest.mark.parametrize(
    "fault", [None, "wrong_original", "duplicate_message", "operation_changed"]
)
def test_only_the_saved_delivery_operation_is_reconciled(monkeypatch, fault):
    op = str(uuid4())
    posts = []
    session = {
        "conversation": {"id": "chat"},
        "agent_definition": {"id": "version", "agent_definition_id": "root"},
        "memory_subject": {"id": "subject"},
    }
    saved = [{"id": "message", "content": "Hello", "role": "user"}]

    async def page(api, route):
        item = {
            "message_id": "message",
            "document_id": "doc",
            "conversation_id": "chat",
            "operation_id": str(uuid4())
            if fault == "operation_changed" and posts
            else op,
            "status": "retained" if posts else "uncertain",
            "check_count": 3,
        }
        return {"items": [item, item] if fault == "duplicate_message" else [item]}

    async def send(api, route, data):
        assert not posts
        posts.append((route, data))

    async def read(api, route):
        assert route.endswith("/sources/doc")
        return {
            "delivery": {"operation_id": op},
            "content": "Hello",
            "native_original_text": json.dumps(
                {
                    "message_id": "message",
                    "content": "Other" if fault == "wrong_original" else "Hello",
                    "speaker": "user",
                    "status": "accepted",
                    "conversation_id": "chat",
                    "definition_version_id": "version",
                }
            ),
        }

    async def tick(seconds):
        pass

    monkeypatch.setattr(proof, "page", page)
    monkeypatch.setattr(proof, "post_json", send)
    monkeypatch.setattr(proof, "get_json", read)
    monkeypatch.setattr(proof.asyncio, "sleep", tick)
    call = proof.delivery_proof(None, session, saved, lambda: None)
    if fault:
        with pytest.raises(ValueError):
            asyncio.run(call)
    else:
        assert asyncio.run(call)["delivery_retries"] == [op]
    if fault == "duplicate_message":
        assert not posts
    else:
        assert posts == [
            (
                f"/api/v3/memory/subjects/subject/characters/root/deliveries/{op}/retry",
                {"expected_check_count": 3},
            )
        ]


def test_late_public_events_can_settle_but_not_conflict(monkeypatch):
    export = {
        "observations": [
            {
                "records": [
                    {
                        "type": "model_request.started",
                        "value": {"request_id": "expected"},
                    }
                ]
            }
        ]
    }
    events = iter([[], ["expected"], ["other"]])

    async def read(*args, **kwargs):
        ids = next(events)
        return {
            "total": len(ids),
            "items": [
                {"type": "model.request.started", "payload": {"request_id": item}}
                for item in ids
            ],
        }

    monkeypatch.setattr(proof, "get_json", read)
    assert len(asyncio.run(proof.settled_events(None, "id", export, lambda: None))) == 1
    with pytest.raises(ValueError, match="conflicting_browser_provider_events"):
        asyncio.run(proof.settled_events(None, "id", export, lambda: None))
