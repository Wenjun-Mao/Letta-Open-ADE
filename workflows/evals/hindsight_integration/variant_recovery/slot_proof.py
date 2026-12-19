"""Check first-valid slot identities and trace protected omissions without content."""

from datetime import datetime

from workflows.evals.hindsight_integration.checkpoint_evidence import (
    partial_session_receipts,
    sealed_evidence,
)
from workflows.evals.hindsight_integration.live_artifacts import (
    journal_bodies,
    reference,
)
from workflows.evals.hindsight_integration.live_readbacks import (
    session_identities,
    validate_session_bindings,
)
from workflows.evals.hindsight_integration.models import Capture
from workflows.evals.hindsight_integration.records import digest, load_sealed, read_json
from workflows.evals.hindsight_integration.wire_capture import require

EXCLUDED = "CaptureQualificationError:attempt_capture_gap_or_private_input"


def confirm_exclusion(part, request, bodies):
    rid = part["phase_run_id"]
    meta = request["metadata"]
    require(
        part["run"]["id"] == rid == part["export"]["run_id"] == meta["run_id"]
        and meta["conversation_id"] == part["run"]["conversation_id"]
        and all(meta[k] == v for k, v in part["scope"].items())
        and all(digest(part[k]) in bodies for k in ("run", "state", "export")),
        "excluded_request_scope_or_journal_mismatch",
    )
    matching = [
        r
        for attempt in part["export"]["observations"]
        if attempt["attempt_id"] == meta["attempt_id"]
        for r in attempt["records"]
        if r["type"].startswith("model_request.")
    ]
    require(
        any(
            a["type"] == "model_request.started"
            and a["value"] == {"limitation": "private_fields_excluded"}
            and b["type"] == "model_request.finished"
            and b["value"]["router_request_id"] == request["request_id"]
            and b["value"]["request_id"] == meta["ade_request_id"]
            for a, b in zip(matching, matching[1:])
        ),
        "omission_not_joined_to_worker",
    )


def verify_wire(history, request, *, excluded):
    identity = ("router_request", request["request_id"])
    require(identity not in history.ids, "duplicate_router_request")
    history.ids.add(identity)
    if request["input_complete"] is False:
        require(
            excluded
            and request.get("limitation") == "private_fields_excluded"
            and "body" not in request
            and "raw_body_utf8" not in request,
            "unexpected_incomplete_wire",
        )
        return True
    controls = {k: v for k, v in request["body"].items() if k != "messages"}
    require(
        request["input_complete"] is True
        and digest(controls) == history.base.wire_controls_sha256,
        "wire_controls_changed",
    )
    return False


def inspect_slot(history, root, row, wires, run, previous, end):
    path = root / "run/attempts" / row["attempt"]
    capture, sha = load_sealed(path / "capture.json", "assessment-capture", Capture)
    started = datetime.fromisoformat(
        read_json(path / "attempt.json")["payload"]["started_at"]
    )
    require(
        previous <= started.timestamp() <= capture.captured_at.timestamp() <= end
        and sha == row["capture_sha256"],
        "recovery_attempt_order_or_identity",
    )
    source, probe = partial_session_receipts(path)
    ids = session_identities(source, probe)
    require(
        len(ids) == 5 and history.sessions.isdisjoint(ids), "reused_recovery_session"
    )
    history.sessions.update(ids)
    expected_scope = {
        "workspace_id": history.base.workspace,
        "subject_id": source["memory_subject"]["id"],
        "character_root_id": source["agent_definition"]["agent_definition_id"],
    }
    validate_session_bindings(
        source,
        probe,
        expected_scope,
        source_conversation_id=source["conversation"]["id"],
        probe_conversation_id=probe["conversation"]["id"],
        runtime=run.runtime,
        persona_key=run.assessment_arm.persona_key,
    )
    excluded = row.get("error") == EXCLUDED
    # Successful collections and journals are already checked by build_report.
    # A rejected continuation has no successful manifest; prove the actual omission.
    if excluded:
        bodies = set()
        for service in ("api-http", "router-http"):
            index = path / service / "index.json"
            bodies.update(journal_bodies(path, reference(path, index)))
        require(
            digest(source) in bodies
            and digest(probe) in bodies
            and read_json(path / "failure.json")
            == {"stage": "capture", "error": EXCLUDED},
            "unverified_capture_failure",
        )
    else:
        provenance = capture.observation.product_capture
        require(
            provenance is not None and provenance.manifest_file == "product-slot.json",
            "unexpected_manifest",
        )
        manifest = read_json(path / provenance.manifest_file)["payload"]
        require(
            [ref["path"] for ref in manifest["collections"]]
            == ["product/setup-01/collection.json", "product/probe/collection.json"],
            "unexpected_collection_paths",
        )
    case = next(c for c in run.cases if c.case_id == row["case_id"])
    omitted = False
    for phase, session in (("setup-01", source), ("probe", probe)):
        folder = path / "product" / phase
        if phase == "probe" and omitted:
            require(not folder.exists(), "probe_after_invalid_setup")
            break
        part, _ = sealed_evidence(folder / "collection.json", "product-run-collection")
        identity = ("run", part["run"]["id"])
        require(
            identity not in history.ids
            and part["run"]["status"] == "succeeded"
            and part["source"] == run.assessment_arm.source
            and part["scope"] == expected_scope
            and part["expected_input"]
            == (case.prompt if phase == "probe" else case.history[0].content)
            and part["fresh_probe"] == (phase == "probe")
            and part["run"]["conversation_id"] == session["conversation"]["id"],
            "changed_or_duplicate_recovery_run",
        )
        history.ids.add(identity)
        for wire in part["wires"]:
            req = wire["request"]
            require(req["metadata"]["run_id"] == identity[1], "wrong_run_in_wire")
            if excluded:
                require(digest(wire) in bodies, "excluded_wire_not_in_journal")
            if verify_wire(history, req, excluded=excluded):
                confirm_exclusion(part, req, bodies)
                omitted = True
            wires[req["request_id"]] = digest(wire)
        if phase == "probe" and not excluded:
            (successful,) = [
                item["id"]
                for item in part["export"]["saved_attempts"]
                if item["status"] == "succeeded"
            ]
            answers = {
                w["request"]["request_id"]
                for w in part["wires"]
                if w["request"]["metadata"]["attempt_id"] == successful
                and w["request"]["metadata"]["role"] == "conversation"
            }
            ordered = read_json(folder / "validation.json")["requests"]
            answer = [
                r["router_request_id"]
                for r in ordered
                if r["router_request_id"] in answers
            ][-1]
            history.selected[row["attempt"]] = {
                "run_id": run.run_id,
                "attempt": row["attempt"],
                "capture_sha256": sha,
                "answer_request_id": answer,
                "reply": capture.observation.reply,
                "case_id": row["case_id"],
                "repeat": row["repeat"],
                "probe_collection": (folder / "collection.json")
                .relative_to(root)
                .as_posix(),
            }
    require(omitted == excluded, "unconfirmed_private_omission")
    return capture.captured_at.timestamp()
