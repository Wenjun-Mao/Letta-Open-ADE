"""Validate activation-bound inventories and collect public state before shutdown."""

import hashlib
import json
import re
from uuid import UUID


def unique_object(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("paired_checkpoint_duplicate_json_key")
    return value


def evidence_json(path):
    if path.resolve() != path or not path.is_file():
        raise ValueError("paired_checkpoint_missing_or_unowned_evidence_file")
    value = json.loads(path.read_bytes(), object_pairs_hook=unique_object)
    if not isinstance(value, dict):
        raise ValueError("paired_checkpoint_expected_evidence_object")
    return value


def evidence_digest(value):
    return hashlib.sha256(
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode()
    ).hexdigest()


def sealed_evidence(path, kind):
    record = evidence_json(path)
    digest = record.pop("sha256", None)
    if (
        set(record) != {"kind", "format_version", "payload"}
        or record["kind"] != kind
        or type(record["format_version"]) is not int
        or record["format_version"] != 1
        or digest != evidence_digest(record)
    ):
        raise ValueError("paired_checkpoint_invalid_sealed_evidence")
    return record["payload"], digest


def check_source(source, lease):
    if (
        source.get("source_revision") != lease.source_revision
        or source.get("activation_id") != lease.activation_id
    ):
        raise ValueError("paired_checkpoint_evidence_source_or_activation_mismatch")


def load_browser_runs(path, lease):
    value = evidence_json(path)
    if set(value) != {"source_revision", "activation_id", "runs"} or not isinstance(
        value["runs"], list
    ):
        raise ValueError("paired_checkpoint_invalid_browser_inventory")
    check_source(value, lease)
    rows, ids = [], set()
    for item in value["runs"]:
        if not isinstance(item, dict) or set(item) != {"run_id", "conversation_id"}:
            raise ValueError("paired_checkpoint_invalid_browser_run")
        row = {key: str(UUID(value)) for key, value in item.items()}
        if row["run_id"] in ids:
            raise ValueError("paired_checkpoint_duplicate_browser_run")
        ids.add(row["run_id"])
        rows.append(row)
    return rows


def api_read(reads, row, name, route):
    try:
        value = reads.get("api", route, allowed_statuses=(200, 404, 500, 503))
    except OSError as exc:
        value = {"read_error": type(exc).__name__}
    row[name] = value
    if "unavailable_http_status" in value or "read_error" in value:
        row["issues"].append(f"{name}_unavailable")
        return None
    return value


def memory_readbacks(reads, row, subject, character):
    subject, character = str(UUID(subject)), str(UUID(character))
    route = f"/api/v3/memory/subjects/{subject}/characters/{character}"
    for name in ("deliveries", "operations"):
        value = api_read(reads, row, name, f"{route}/{name}?limit=100&offset=0")
        if value is None:
            continue
        scope = value["relationship"]
        if (scope["subject_id"], scope["character_root_id"]) != (subject, character):
            raise ValueError("paired_checkpoint_relationship_identity_mismatch")
        if value["total"] != len(value["items"]):
            row["issues"].append(f"{name}_page_incomplete")


def partial_session_receipts(path):
    """Recover identities only from real successful session-creation receipts."""
    journal = path / "api-http"
    if journal.resolve() != journal:
        raise ValueError("paired_checkpoint_unowned_api_journal")
    result = []
    for request_path in sorted(journal.glob("*.request.json")):
        request = evidence_json(request_path)
        if (
            request["method"] != "POST"
            or request["url"] != "http://ade-api:8000/api/v3/evaluation-sessions"
        ):
            continue
        response_path = request_path.with_suffix("").with_suffix(".response.json")
        if response_path.exists():
            response = evidence_json(response_path)
            if response["status"] == 201 and response["input_complete"]:
                result.append(response["body"])
    return result


def product_readbacks(reads, product_run, lease):
    invocation = evidence_json(product_run / "invocation.json")
    source = invocation["source"]
    check_source(source, lease)
    arm = invocation.get("arm", source.get("arm"))
    if arm is not None and not re.fullmatch(r"[a-z][a-z0-9_-]{0,79}", arm):
        raise ValueError("paired_checkpoint_invalid_product_arm")
    directory = product_run / "run"
    binding = {"run_id": None, "arm": arm, "issues": []}
    if not (directory / "run.json").exists():
        binding["issues"].append("run_not_prepared")
        return binding, []
    plan, run_hash = sealed_evidence(directory / "run.json", "assessment-run")
    if plan.get("assessment_arm") is not None:
        frozen = plan["assessment_arm"]
        if (
            frozen["source"] != source
            or arm not in ("original", "variant")
            or arm != frozen["role"]
            or plan["run_id"] != invocation.get("run_id")
            or plan["suite_revision"] != invocation.get("scope")
            or plan["repeats"] != invocation.get("repeats")
            or [case["case_id"] for case in plan["cases"]] != invocation.get("cases")
        ):
            raise ValueError("paired_checkpoint_arm_or_schedule_mismatch")
    if (
        plan["mode"] != "live_capture"
        or plan["evaluator_revision"] != lease.source_revision
        or not re.fullmatch(r"[a-z][a-z0-9-]{0,79}", plan["run_id"])
        or type(plan["repeats"]) is not int
        or not 1 <= plan["repeats"] <= 100
    ):
        raise ValueError("paired_checkpoint_invalid_product_plan")
    binding["run_id"] = plan["run_id"]
    attempt_root = directory / "attempts"
    if attempt_root.resolve() != attempt_root:
        raise ValueError("paired_checkpoint_unowned_attempts")
    cases = {case["case_id"]: case for case in plan["cases"]}
    if (
        not cases
        or len(cases) != len(plan["cases"])
        or any(not re.fullmatch(r"[a-z][a-z0-9-]{0,79}", case_id) for case_id in cases)
    ):
        raise ValueError("paired_checkpoint_invalid_product_cases")
    schedule = {
        f"{case_id}-r{repeat:03d}": (case_id, repeat)
        for case_id in cases
        for repeat in range(1, plan["repeats"] + 1)
    }
    if any(path.name not in schedule for path in attempt_root.glob("*")):
        raise ValueError("paired_checkpoint_unregistered_attempt")

    rows = []
    for name, (case_id, repeat) in schedule.items():
        path = attempt_root / name
        row = {
            "attempt": name,
            "case_id": case_id,
            "repeat": repeat,
            "conversation_ids": {},
            "issues": [],
        }
        rows.append(row)
        if path.resolve() != path:
            raise ValueError("paired_checkpoint_unowned_attempt")
        if not path.exists():
            row["issues"].append("attempt_not_started")
            continue
        attempt, attempt_hash = sealed_evidence(
            path / "attempt.json", "assessment-attempt"
        )
        if (
            attempt["case_id"] != case_id
            or attempt["repeat"] != repeat
            or attempt["run_sha256"] != run_hash
            or attempt["case_sha256"] != evidence_digest(cases[case_id])
        ):
            raise ValueError("paired_checkpoint_attempt_binding_mismatch")
        observation = {}
        if (path / "capture.json").exists():
            capture, _ = sealed_evidence(path / "capture.json", "assessment-capture")
            observation = capture["observation"]
            if (
                capture["attempt_sha256"] != attempt_hash
                or observation["mode"] != plan["mode"]
            ):
                raise ValueError("paired_checkpoint_capture_binding_mismatch")
            row["capture_status"] = observation["status"]
        else:
            row["issues"].append("capture_missing")
        evaluation_attempt_readbacks(reads, path, row, observation)
    return binding, rows


def evaluation_attempt_readbacks(reads, path, row, observation):
    names = ("source_conversation_id", "probe_conversation_id")
    identities = {name: observation.get(name) for name in names}
    raw_scope = observation.get("source_scope")
    scope = (raw_scope["subject"], raw_scope["character_root"]) if raw_scope else None
    if not scope or not all(identities.values()):
        receipts = partial_session_receipts(path)
        if len(receipts) > len(names):
            raise ValueError("paired_checkpoint_ambiguous_session_receipts")
        for name, session in zip(names, receipts):
            identity = session["conversation"]["id"]
            bound_scope = (
                session["memory_subject"]["id"],
                session["agent_definition"]["agent_definition_id"],
            )
            if identities[name] not in (None, identity) or scope not in (
                None,
                bound_scope,
            ):
                raise ValueError("paired_checkpoint_session_receipt_mismatch")
            identities[name], scope = identity, bound_scope
    for name, identity in identities.items():
        if identity is None:
            row["issues"].append(f"{name}_missing")
            continue
        identity = str(UUID(identity))
        row["conversation_ids"][name] = identity
        route = f"/api/v3/evaluation-sessions/{identity}/state?message_limit=200"
        state = api_read(reads, row, name, route)
        if state is not None:
            chat = state["conversation"]
            if (
                chat["id"] != identity
                or chat["purpose"] != "evaluation"
                or (scope and chat["memory_subject_id"] != scope[0])
            ):
                raise ValueError("paired_checkpoint_evaluation_identity_mismatch")
            if chat["messages_truncated"]:
                row["issues"].append(f"{name}_page_incomplete")
    if scope:
        memory_readbacks(reads, row, *scope)
    else:
        row["issues"].append("relationship_scope_missing")


def browser_readbacks(reads, inventory):
    rows, registered, chats = [], {}, {}
    for item in inventory:
        registered.setdefault(item["conversation_id"], set()).add(item["run_id"])
    for item in inventory:
        run_id, conversation_id = item["run_id"], item["conversation_id"]
        if conversation_id not in chats:
            chat = chats[conversation_id] = {"issues": []}
            route = f"/api/v3/agent-studio/sessions/{conversation_id}"
            state = api_read(reads, chat, "state", route + "/state?message_limit=200")
            if state is not None:
                if state["id"] != conversation_id or state["purpose"] != "agent_studio":
                    raise ValueError("paired_checkpoint_browser_session_mismatch")
                observed = {
                    msg["run_id"] for msg in state["messages"] if msg["role"] == "user"
                }
                chat["unregistered_run_ids"] = sorted(
                    str(UUID(run)) for run in observed - registered[conversation_id]
                )
                if chat["unregistered_run_ids"]:
                    chat["issues"].append("browser_inventory_missing_runs")
                if state["messages_truncated"]:
                    chat["issues"].append("browser_state_page_incomplete")
                session = api_read(reads, chat, "session", route)
                if session is not None:
                    subject, definition = (
                        session["memory_subject"],
                        session["agent_definition"],
                    )
                    if (
                        session["conversation"]["id"] != conversation_id
                        or subject["id"] != state["memory_subject_id"]
                        or definition["id"] != state["agent_definition_id"]
                    ):
                        raise ValueError("paired_checkpoint_browser_scope_mismatch")
                    memory_readbacks(
                        reads, chat, subject["id"], definition["agent_definition_id"]
                    )
        chat = chats[conversation_id]
        row = {**item, "chat": chat, "issues": list(chat["issues"])}
        rows.append(row)
        state = chat["state"]
        if "state_unavailable" in chat["issues"]:
            continue
        route = f"/api/v3/runs/{run_id}"
        run = api_read(reads, row, "run", route)
        if run is None:
            continue
        if (run["id"], run["conversation_id"]) != (run_id, conversation_id):
            raise ValueError("paired_checkpoint_browser_run_mismatch")
        events = api_read(
            reads, row, "event_log", route + "/event-log?limit=500&after_sequence=0"
        )
        if events is not None:
            if any(event["run_id"] != run_id for event in events["items"]):
                raise ValueError("paired_checkpoint_browser_event_run_mismatch")
            if not events["items"] or events["total"] != len(events["items"]):
                row["issues"].append("browser_event_log_incomplete")
        messages = [msg for msg in state["messages"] if msg["run_id"] == run_id]
        roles = [msg["role"] for msg in messages]
        if roles.count("user") != 1 or (
            run["status"] == "succeeded" and roles.count("assistant") != 1
        ):
            row["issues"].append("browser_saved_messages_incomplete")
        deliveries = chat.get("deliveries", {})
        delivered = {
            item["message_id"]
            for item in deliveries.get("items", [])
            if item["conversation_id"] == conversation_id
        }
        if not {msg["id"] for msg in messages} <= delivered:
            row["issues"].append("browser_delivery_evidence_missing")
    return rows
