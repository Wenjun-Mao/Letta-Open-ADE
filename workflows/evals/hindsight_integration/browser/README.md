# Part A: Studio saved-input Retry

Run once per journey against the admitted, isolated candidate through its Mac
loopback SSH tunnel. Use `ordinary`, `broken-observation`, `late-ack`, and
`return-before-forward` in separate invocations. Each invocation uses a fresh
Chrome profile and new synthetic chats. Do not run them concurrently.

```sh
PLAYWRIGHT_PATH=/absolute/path/to/node_modules/playwright \
ADE_BROWSER_SSH_HOST=<admitted-host-alias> \
ADE_ACTIVATION=<lease-name> \
ADE_BROWSER_RECEIPT=<fresh-receipt-name> \
ADE_BROWSER_ORIGIN=http://127.0.0.1:18020 \
ADE_BROWSER_EVIDENCE=/absolute/path/to/private/activation-evidence \
ADE_REVISION=<full-candidate-sha> \
ADE_ACTIVATION_ID=<activation-uuid> \
node workflows/evals/hindsight_integration/browser/retry.mjs ordinary
```

Use actual values for the tunnel port, revision and activation ID. The evidence
parent must already exist and be private. The adjacent `control.mjs` uses a single SSH session
to enforce the activation fence, give each command a
deadline, and clean up ambiguous stop/hold results on `closeControl()`.
`verify-run` returns `{run, state, events}` where `state` is the unwrapped
Studio `/sessions/{id}/state` body and `events` is the complete flat event list.
The revision and activation inputs label evidence; they do not attest deployment
identity or replace admission.

Each private child directory has `browser-runs.json` in the closeout manifest
format, including the normal setup run. Combine those rows across invocations,
including failures, before paired closeout. `timeline.jsonl` records projected
CDP frames, browser requests, fault timing, UI checkpoints and operator reads.
The broken-observation fault aborts the first status GET and the new EventSource
connection at the browser boundary; reconnects for that run stay blocked so
recovery cannot be credited to SSE. It does not simulate a mid-frame disconnect.
An incomplete inventory is a failed journey, not evidence of no writes.
Delivery operation IDs are recorded for native reconciliation; this script does
not retry delivery or qualify native retention, backup, or shutdown.


Run the local transport fixture with `PLAYWRIGHT_PATH` set, using
`node --test workflows/evals/hindsight_integration/browser/transport.test.mjs`.
It exercises the gates and Chromium's real EventSource observation on loopback,
not Studio. For live work first verify the tunnel, startup and supervisor
[as documented](../operations.md). The host controller checks activation,
build and worker readiness against the web proxy before Studio writes.
On interruption it restores the native service; a held request expires at
the proxy without being forwarded unless explicitly released after observation.

For each completed journey place the private inventory under the owned
evidence root. Through the isolated operator runner use
`-m workflows.evals.hindsight_integration.browser_proof --runs /evidence/NAME.json --out /evidence/PROOF`.
This checks the worker/Router capture, paused and successful lookups, and
retained native originals. It may reconcile a failed or uncertain delivery
once by existing operation ID. Never issue a saved-input Retry outside Studio.
Use new evidence paths for every invocation, even after a failed test.
