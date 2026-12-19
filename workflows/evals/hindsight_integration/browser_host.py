"""Lease-fenced browser controls on the candidate host; no keys cross SSH."""

import argparse
import json
from pathlib import Path
import select
import sys
import time
import urllib.request
from uuid import UUID, uuid4

from .backup_readbacks import PublicReads
from .operations import create_record, stop_owned
from .safety_host import OwnedControls


def saved_run(reads, request):
    run_id = str(UUID(request["run_id"]))
    conversation_id = str(UUID(request["conversation_id"]))
    route = f"/api/v3/runs/{run_id}"
    run = reads.get("api", route)
    if run["id"] != run_id or run["conversation_id"] != conversation_id:
        raise ValueError("browser_run_identity_mismatch")
    state = reads.get(
        "api",
        f"/api/v3/agent-studio/sessions/{conversation_id}/state?message_limit=200",
    )
    if state["id"] != conversation_id or state["messages_truncated"]:
        raise ValueError("browser_transcript_incomplete")
    events = []
    while True:
        after = events[-1]["sequence"] if events else 0
        page = reads.get("api", route + f"/event-log?limit=100&after_sequence={after}")
        for event in page["items"]:
            if event["run_id"] != run_id or event["sequence"] <= after:
                raise ValueError("browser_event_identity_mismatch")
            events.append(event)
            after = event["sequence"]
        if len(page["items"]) < 100:
            return {"state": state, "events": events, "run": run}


class BrowserControls:
    def __init__(self, controls, output, values):
        self.owned = controls
        self.output = output
        self.reads = PublicReads(output / "http", values)
        self.fault_key = values["INTEGRATION_FAULT_KEY"]
        self.fingerprint = values["INTEGRATION_SOURCE_FINGERPRINT"]
        self.holds = {}
        self.restore_by = None

    def rule(self, path="", body=None):
        request = urllib.request.Request(
            "http://127.0.0.1:18890/control/rules" + path,
            headers={
                "Authorization": "Bearer " + self.fault_key,
                "Content-Type": "application/json",
            },
            data=json.dumps(body).encode() if body is not None else None,
        )
        with self.reads.opener.open(request, timeout=5) as response:
            return json.load(response)

    def hold(self, conversation_id):
        conversation = str(UUID(conversation_id))
        identity = str(uuid4())
        self.holds[identity] = conversation
        result = self.rule(
            body={
                "id": identity,
                "conversation_id": conversation,
                "target": "router_chat",
                "mode": "hold_before_send",
                "hold_seconds": 75,
            }
        )
        if result["id"] != identity or result["conversation_id"] != conversation:
            raise ValueError("wrong_browser_hold")
        return {"hold_id": identity}

    def hold_action(self, action, identity):
        if identity not in self.holds:
            raise ValueError("unknown_browser_hold")
        deadline = time.monotonic() + 135
        while time.monotonic() < deadline:
            if action == "release":
                row = self.rule(f"/{identity}/release", {})
                if not row["released"]:
                    raise ValueError("browser_hold_release_failed")
                del self.holds[identity]
                return {"ok": True}
            row = self.rule(f"/{identity}")
            if row["matched"] and not row["released"]:
                return {"ok": True}
            time.sleep(0.25)
        raise TimeoutError("browser_hold_never_matched")

    def ready(self):
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            self.owned.fence()
            health = self.reads.get(
                "api", "/api/v3/worker-health", allowed_statuses=(200, 503)
            )
            if health.get("unavailable_http_status") == 503:
                time.sleep(1)
                continue
            if (
                not health["worker_ready"]
                or health["source_dirty"]
                or health["source_revision"] != self.owned.lease.source_revision
                or health["source_fingerprint"] != self.fingerprint
            ):
                raise ValueError("wrong_browser_worker_build")
            return health
        raise TimeoutError("browser_worker_recovery_failed")

    def perform(self, action, request):
        self.owned.fence()
        if action == "admit":
            if request["activation_id"] != self.owned.lease.activation_id:
                raise ValueError("foreign_browser_activation")
            health = self.ready()
            return {
                key: health[key]
                for key in (
                    "source_revision",
                    "source_fingerprint",
                    "compatibility_fingerprint",
                )
            }
        if action == "stop-native":
            if self.restore_by is not None or self.holds:
                raise ValueError("overlapping_browser_faults")
            self.owned.perform(action)
            self.restore_by = time.monotonic() + 150
        elif action == "start-native":
            if self.restore_by is None:
                raise ValueError("no_browser_outage")
            self.owned.perform(action)
            self.restore_by = None
            self.ready()
        elif action == "verify-run":
            return saved_run(self.reads, request)
        elif action == "hold":
            if self.restore_by is not None:
                raise ValueError("overlapping_browser_faults")
            return self.hold(request["conversation_id"])
        elif action in {"wait-held", "release"}:
            return self.hold_action(action, request["hold_id"])
        else:
            raise ValueError("unknown_browser_control")
        return {"ok": True}

    def serve(self, stream):
        try:
            while True:
                wait = (
                    300
                    if self.restore_by is None
                    else self.restore_by - time.monotonic()
                )
                if wait <= 0 or not select.select([stream], [], [], wait)[0]:
                    raise TimeoutError("browser_control_inactive")
                line = stream.readline()
                if not line:
                    break
                request = json.loads(line)
                action = request.pop("action")
                result = self.perform(action, request)
                create_record(
                    self.output / f"{time.time_ns()}.json",
                    {
                        "action": action,
                        "result": result,
                        "time": time.time(),
                    },
                )
                print(json.dumps(result), flush=True)
        finally:
            try:
                self.owned.restore()
                # Releasing a hold forwards a paid request. A disconnected
                # observer must leave it to the proxy's bounded fail-closed expiry.
                if self.holds:
                    create_record(self.output / "holds-left-to-expire.json", self.holds)
            except Exception:
                stop_owned(
                    self.owned.lease,
                    docker=self.owned.docker,
                    root=self.owned.root,
                    reason="browser_fault_cleanup_failed",
                )
                raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--environment", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    root, output = args.root.resolve(), args.out.resolve()
    if not output.is_relative_to(root / "evidence"):
        raise ValueError("browser_evidence_must_be_owned")
    controls = OwnedControls(root, args.environment, output)
    controls.fence()
    if (
        Path(__file__).resolve().parents[3].name != controls.lease.source_revision
        or time.time() + 2400 >= controls.lease.dispatch_deadline
        or any(row["state"] != "running" for row in controls.original.values())
    ):
        raise ValueError("browser_activation_not_ready")
    output.mkdir(mode=0o700)
    create_record(
        output / "browser-host.json",
        {
            "source_revision": controls.lease.source_revision,
            "activation_id": controls.lease.activation_id,
            "containers": {name: row["id"] for name, row in controls.original.items()},
        },
    )
    values = {
        name: json.loads(value)
        for name, value in (
            line.split("=", 1) for line in args.environment.read_text().splitlines()
        )
    }
    BrowserControls(controls, output, values).serve(sys.stdin)


if __name__ == "__main__":
    main()
