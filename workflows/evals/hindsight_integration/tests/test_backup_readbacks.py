"""Source-bound closeout coverage without contacting any live service."""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from ..checkpoint_evidence import (
    browser_readbacks,
    load_browser_runs,
    product_readbacks,
)
from ..operations import create_record
from ..records import digest, seal


def lease():
    return SimpleNamespace(source_revision="a" * 40, activation_id=str(uuid4()))


def test_browser_inventory_rejects_duplicate_keys_and_normalized_run_ids(tmp_path):
    owner = lease()
    path = tmp_path / "browser.json"
    row = {"run_id": str(uuid4()), "conversation_id": str(uuid4())}
    data = {
        **vars(owner),
        "runs": [row, {**row, "run_id": row["run_id"].upper()}],
    }
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="duplicate_browser_run"):
        load_browser_runs(path, owner)
    path.write_text('{"runs": [], "runs": []}')
    with pytest.raises(ValueError, match="duplicate_json_key"):
        load_browser_runs(path, owner)
    path.write_text(json.dumps({**vars(owner), "runs": [row]}))
    assert load_browser_runs(path, owner) == [row]


def test_browser_readbacks_join_setup_and_paused_runs_by_saved_ids():
    chat, subject, version, character = (str(uuid4()) for _ in range(4))
    setup, paused, omitted = (str(uuid4()) for _ in range(3))
    messages = [
        {"id": str(uuid4()), "run_id": run, "role": role}
        for run, role in [
            (setup, "user"),
            (setup, "assistant"),
            (paused, "user"),
            (omitted, "user"),
        ]
    ]
    session_route = f"/api/v3/agent-studio/sessions/{chat}"
    memory_route = f"/api/v3/memory/subjects/{subject}/characters/{character}"
    scope = {"subject_id": subject, "character_root_id": character}
    conversation = {
        "id": chat,
        "purpose": "agent_studio",
        "memory_subject_id": subject,
        "agent_definition_id": version,
    }
    replies = {
        session_route: {
            "conversation": conversation,
            "memory_subject": {"id": subject},
            "agent_definition": {"id": version, "agent_definition_id": character},
        },
        session_route + "/state?message_limit=200": {
            **conversation,
            "messages": messages,
            "messages_truncated": False,
        },
        memory_route + "/deliveries?limit=100&offset=0": {
            "relationship": scope,
            "total": len(messages),
            "items": [
                {"message_id": message["id"], "conversation_id": chat}
                for message in messages
            ],
        },
        memory_route + "/operations?limit=100&offset=0": {
            "relationship": scope,
            "total": 0,
            "items": [],
        },
    }
    for run, status in [(setup, "succeeded"), (paused, "paused")]:
        route = f"/api/v3/runs/{run}"
        replies[route] = {"id": run, "conversation_id": chat, "status": status}
        replies[route + "/event-log?limit=500&after_sequence=0"] = {
            "total": 1,
            "items": [{"run_id": run, "sequence": 1}],
        }

    calls = []

    class Reads:
        def get(self, service, path, *, allowed_statuses):
            assert service == "api"
            assert 404 in allowed_statuses
            calls.append(path)
            return replies[path]

    inventory = [{"run_id": run, "conversation_id": chat} for run in (setup, paused)]
    rows = browser_readbacks(Reads(), inventory)
    assert [row["run"]["status"] for row in rows] == ["succeeded", "paused"]
    assert all(row["chat"]["unregistered_run_ids"] == [omitted] for row in rows)
    assert all(row["issues"] == ["browser_inventory_missing_runs"] for row in rows)
    assert calls.count(session_route + "/state?message_limit=200") == 1
    missing_events = f"/api/v3/runs/{paused}/event-log?limit=500&after_sequence=0"
    replies[missing_events] = {"unavailable_http_status": 404}
    assert "event_log_unavailable" in browser_readbacks(Reads(), inventory)[1]["issues"]
    replies[f"/api/v3/runs/{paused}"]["conversation_id"] = str(uuid4())
    with pytest.raises(ValueError, match="browser_run_mismatch"):
        browser_readbacks(Reads(), inventory)


def test_product_roots_keep_same_case_distinct_and_keep_partial_attempts(tmp_path):
    owner = lease()
    case = {"case_id": "q01-relevant"}
    observed = []

    class Reads:
        def get(self, service, path, *, allowed_statuses):
            assert service == "api"
            conversation = path.split("/")[4]
            assert path == (
                f"/api/v3/evaluation-sessions/{conversation}/state?message_limit=200"
            )
            observed.append(conversation)
            return {"unavailable_http_status": 404}

    identities = []
    for arm in ("original", "variant"):
        root = tmp_path / arm
        create_record(root / "invocation.json", {"source": vars(owner), "arm": arm})
        plan = seal(
            "assessment-run",
            {
                "run_id": arm + "-01",
                "mode": "live_capture",
                "evaluator_revision": owner.source_revision,
                "repeats": 2,
                "cases": [case],
            },
        )
        create_record(root / "run/run.json", plan)
        attempt = root / "run/attempts/q01-relevant-r001"
        create_record(
            attempt / "attempt.json",
            seal(
                "assessment-attempt",
                {
                    "run_sha256": plan["sha256"],
                    "case_sha256": digest(case),
                    "case_id": case["case_id"],
                    "repeat": 1,
                },
            ),
        )
        conversation, subject, character = (str(uuid4()) for _ in range(3))
        identities.append(conversation)
        create_record(
            attempt / "api-http/00001.request.json",
            {"method": "POST", "url": "http://ade-api:8000/api/v3/evaluation-sessions"},
        )
        create_record(
            attempt / "api-http/00001.response.json",
            {
                "status": 201,
                "input_complete": True,
                "body": {
                    "conversation": {"id": conversation},
                    "memory_subject": {"id": subject},
                    "agent_definition": {"agent_definition_id": character},
                },
            },
        )

        class PartialReads(Reads):
            def get(self, service, path, *, allowed_statuses):
                if path.startswith(
                    f"/api/v3/memory/subjects/{subject}/characters/{character}/"
                ):
                    return {"unavailable_http_status": 404}
                return super().get(service, path, allowed_statuses=allowed_statuses)

        binding, (started, undispatched) = product_readbacks(
            PartialReads(), root, owner
        )
        assert (binding["arm"], binding["run_id"]) == (arm, arm + "-01")
        assert started["conversation_ids"] == {"source_conversation_id": conversation}
        assert "capture_missing" in started["issues"]
        assert "source_conversation_id_unavailable" in started["issues"]
        assert undispatched["issues"] == ["attempt_not_started"]
        with pytest.raises(ValueError, match="source_or_activation_mismatch"):
            product_readbacks(PartialReads(), root, lease())
    assert observed == identities
