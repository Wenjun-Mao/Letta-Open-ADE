"""Check saved Studio turns independently; never send a turn or retry a reply."""

import argparse
import asyncio
import json
import os
from pathlib import Path
import time
from uuid import UUID

import httpx

from .capture_validation import qualify_run_capture
from .checkpoint_evidence import load_browser_runs
from .live_bindings import wire_records
from .live_runner import require_admission
from .operations import Lease
from .product_views import memory_path, page
from .public_http import PublicRecordingTransport, get_json, post_json
from .records import seal, write_new
from .wire_capture import require


async def delivery_proof(api, session, saved, fence):
    route = memory_path(session)
    expected = {row["id"]: row for row in saved}
    identities = {}
    retried = set()
    deadline = time.monotonic() + 180
    while True:
        fence()
        deliveries = await page(api, route + "/deliveries")
        rows = [d for d in deliveries["items"] if d["message_id"] in expected]
        current = {d["message_id"]: d["operation_id"] for d in rows}
        require(
            current.keys() == expected.keys()
            and len(rows) == len(set(current.values())) == len(expected)
            and len({d["document_id"] for d in rows}) == len(rows)
            and all(
                d["conversation_id"] == session["conversation"]["id"] for d in rows
            ),
            "missing_or_duplicate_browser_delivery",
        )
        require(
            not identities or identities == current, "browser_delivery_identity_changed"
        )
        identities = current
        if all(d["status"] == "retained" for d in rows):
            break
        if time.monotonic() >= deadline:
            raise TimeoutError("browser_delivery_not_retained")
        for d in rows:
            op = str(UUID(d["operation_id"]))
            if d["status"] in {"failed", "uncertain"} and op not in retried:
                fence()
                await post_json(
                    api,
                    route + f"/deliveries/{op}/retry",
                    {"expected_check_count": d["check_count"]},
                )
                retried.add(op)
        await asyncio.sleep(2)
    for row in rows:
        doc = await get_json(api, route + "/sources/" + row["document_id"])
        original = json.loads(doc["native_original_text"])
        source = expected[row["message_id"]]
        require(
            doc["delivery"]["operation_id"] == row["operation_id"]
            and original["message_id"] == source["id"]
            and original["speaker"] == source["role"]
            and original["content"] == doc["content"] == source["content"]
            and original["conversation_id"] == session["conversation"]["id"]
            and original["definition_version_id"] == session["agent_definition"]["id"]
            and original["status"]
            == ("accepted" if source["role"] == "user" else "committed"),
            "browser_original_mismatch",
        )
    return {"operations": identities, "delivery_retries": sorted(retried)}


def verify_lookup(export):
    attempts = {row["id"]: row["attempt_number"] for row in export["saved_attempts"]}
    groups = {
        attempts[row["attempt_id"]]: row["records"] for row in export["observations"]
    }
    require(
        len(groups)
        == len(attempts)
        == len(export["observations"])
        == len(export["saved_attempts"])
        and set(groups) in ({1}, {1, 2}),
        "unexpected_browser_attempts",
    )
    if len(groups) == 1:
        return
    first = groups[1]
    require(
        not any(
            row["type"] == "model_request.started"
            and row["value"]["operation"] != "catalog"
            for row in first
        ),
        "paused_browser_attempt_reached_model",
    )

    def automatic(attempt, kind):
        return [
            row["value"]["bank_id"]
            for row in groups[attempt]
            if row["type"] == "memory_lookup." + kind
            and row["value"]["phase"] == "automatic"
        ]

    failed, completed = automatic(1, "failed"), automatic(2, "completed")
    require(
        len(failed) == 1
        and failed == completed
        and automatic(1, "started") == automatic(2, "started") == failed,
        "expected_failed_then_fresh_scoped_recall",
    )


async def settled_events(api, rid, export, fence):
    expected = {
        row["value"]["request_id"]
        for observation in export["observations"]
        for row in observation["records"]
        if row["type"] == "model_request.started"
    }
    # Public provider events may be finalized just after the saved reply.
    deadline = time.monotonic() + 15
    while True:
        fence()
        page = await get_json(
            api, f"/api/v3/runs/{rid}/event-log", params={"limit": 500}
        )
        require(len(page["items"]) == page["total"], "incomplete_browser_event_log")
        actual = [
            row["payload"]["request_id"]
            for row in page["items"]
            if row["type"] == "model.request.started"
        ]
        require(
            len(set(actual)) == len(actual) and set(actual) <= expected,
            "conflicting_browser_provider_events",
        )
        if len(actual) == len(expected):
            return page["items"]
        if time.monotonic() >= deadline:
            raise TimeoutError("missing_browser_provider_events")
        await asyncio.sleep(0.5)


async def check_run(api, router, pair, session, source, fence):
    rid, cid = str(UUID(pair["run_id"])), str(UUID(pair["conversation_id"]))
    run = await get_json(api, f"/api/v3/runs/{rid}")
    state = await get_json(api, f"/api/v3/agent-studio/sessions/{cid}/state")
    require(
        run["id"] == rid
        and run["conversation_id"] == state["id"] == cid
        and session["conversation"]["id"] == cid
        and state["purpose"] == "agent_studio"
        and session["agent_definition"]["id"] == state["agent_definition_id"]
        and not state["messages_truncated"],
        "browser_session_mismatch",
    )
    saved = [m for m in state["messages"] if m["run_id"] == rid]
    require(
        [m["role"] for m in saved] == ["user", "assistant"],
        "unexpected_browser_messages",
    )
    export = await get_json(api, f"/api/v3/private-observations/runs/{rid}")
    events = await settled_events(api, rid, export, fence)
    wires = await wire_records(router, run_id=rid)
    scope = {
        "workspace_id": export["workspace_id"],
        "subject_id": session["memory_subject"]["id"],
        "character_root_id": session["agent_definition"]["agent_definition_id"],
    }
    result = qualify_run_capture(
        run=run,
        export=export,
        state=state,
        wires=wires,
        scope=scope,
        expected_input=saved[0]["content"],
        source=source,
        fresh_probe=False,
        events=events,
    )
    verify_lookup(export)
    proof = await delivery_proof(api, session, saved, fence)
    return {**result, **proof, "attempts": run["attempt_count"], "conversation_id": cid}


def client(role, root):
    return httpx.AsyncClient(
        base_url={"API": "http://ade-api:8000", "ROUTER": "http://model-router:8010"}[
            role
        ],
        headers={
            "Authorization": "Bearer " + os.environ[f"ADE_INTEGRATION_{role}_KEY"]
        },
        transport=PublicRecordingTransport(root / role.lower()),
        timeout=30,
    )


async def audit(path, out):
    root = Path("/activation")
    lease = Lease.load(root)

    def fence():
        require_admission(root, lease, 1800)

    fence()
    require(
        path.resolve().is_relative_to("/evidence")
        and out.absolute() == out.resolve()
        and out.resolve().is_relative_to("/evidence")
        and lease.source_revision == os.environ["ADE_INTEGRATION_SOURCE_REVISION"],
        "foreign_browser_run",
    )
    inventory = load_browser_runs(path, lease)
    require(bool(inventory), "empty_browser_proof")
    source = {
        "source_revision": lease.source_revision,
        "activation_id": lease.activation_id,
        "source_fingerprint": os.environ["ADE_INTEGRATION_SOURCE_FINGERPRINT"],
        "source_dirty": "false",
    }
    out.mkdir(mode=0o700)
    rows = []
    async with client("API", out) as api, client("ROUTER", out) as router:
        sessions = await page(api, "/api/v3/agent-studio/sessions")
        by_id = {s["conversation"]["id"]: s for s in sessions["items"]}
        for pair in inventory:
            fence()
            session = by_id[pair["conversation_id"]]
            result = await check_run(api, router, pair, session, source, fence)
            rows.append(result)
            write_new(
                out / (result["run_id"] + ".json"), seal("browser-saved-run", result)
            )
    write_new(
        out / "proof.json", seal("browser-proof", {"source": source, "results": rows})
    )
    print(json.dumps({"runs": len(rows), "attempts": [r["attempts"] for r in rows]}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    options = parser.parse_args()
    asyncio.run(audit(options.runs, options.out))
