# Agent Studio Retry and Mandarin contrasts

2026-12-11 | Mac main, source inspected at `3fb7be9`. Proposed offline slice of
[Hindsight integration](hindsight-integration.md#later-stages-retained-direction-outside-this-execution-package).
Not Stage 2 qualification. The user chose both, reliable chat first, then the
Mandarin cases. These boundaries and implementation choices are the planner's
proposal. Execution requires a separate manual handoff; prior Stage 1 and
abandoned stabilization work confer no authority.

**Morning outcome.** In the real Studio UI against a controlled offline API,
Retry of a saved message shows the committed reply once without reloading, and
moving between chats cannot lose the newly selected chat. The existing offline
kit can also rehearse when Xiaotang should decide, offer alternatives or leave
a preference out. It must not claim that she has improved. Both deliverables
matter; separately report incomplete work.

[PC-01/02/03/05/08/09/12/14](../product-contract.md), [ADR 0072](../adr/0072-hindsight-outbox-and-saved-input-retry.md)
and [ADR 0069](../adr/0069-offline-character-assessment-kit.md) apply. No product
decision changes. Prefer repairing UI ownership over changing server identity
or hiding pause events. Prefer a controlled contrast over prompting Xiaotang
to always be terse. No new model calls, scorer or memory mechanism.

## A. Make saved-input Retry and chat switching reliable

1. On primary Mac `main`, inspect status, active changes, package scripts and
   the V3 run/retry and SSE contracts. Use installed tools. Start with tracked
   synthetic regressions in [Agent Studio](../../apps/ade-web/src/features/agent-studio/).
   Reproduce before fixing. Existing async tests mock the event stream, so
   exercise the real parser/listeners, monitor, controller and rendered
   `AgentStudioView` with only network/navigation/environment seams simulated.
   Use deterministic deferred reads, a controllable EventSource and timers.
   Do not require local audit files, a database, a real router or provider.
2. In `event-stream.ts` and `use-run-monitor.ts`, a replayed event is not
   authoritative for the active attempt. A new stream can replay from zero;
   Retry reuses the run ID. Reconcile fresh run state for the current monitor,
   ignore obsolete reads and keep polling through stale pause, stream failure
   or transient read failure. Avoid a close/reopen loop or duplicate pollers.
   Respect real pause, success, cancellation and failure. Do not rely solely
   on attempt number: pending may still have the previous attempt count.
3. In `use-agent-studio.ts`, converge immediate and monitored quiescent paths
   on guarded readback of the saved run, transcript, event history, activity
   and session. Preserve the Retry key on ambiguous replay of the same paused
   attempt; scope it to the right run and attempt. A failed readback needs an
   honest recoverable state, not silent success, another turn or a stuck busy
   flag. Own recovery from the moment Retry is acknowledged, before the first
   GET. Decouple display of saved messages from ancillary reads. Separate
   reply Retry from memory-delivery Retry and retention status.
4. In `resource-actions.ts` and the controller, bind action completion to the
   originating selection generation before invalidating any current reads
   and after awaits, including errors. A workspace list refresh is not a
   reason to replace the active chat. Preserve older pages and evidence
   navigation semantics. The controller is already over 400 lines: keep
   monitoring logic with its owner; extract cohesive reconciliation or
   shared test fixtures rather than enlarging a catch-all module.

**Proof after fixes.** Re-run each failing interleaving plus existing tests.
Use visible text, IDs and request history, not just a callback spy:

- Start from a loaded paused conversation, click the real Retry control,
  replay attempt one's pause while the next attempt runs, then finish.
  Assert continued observation through success with no restart loop. Repeat
  with lost SSE and polling only, immediate success, and lost acknowledgement
  followed by idempotent replay. No new turn POST, same saved run/input,
  exactly one user and its corresponding assistant in the latest transcript,
  updated activity/history, no stale pause or busy state. No reselection or
  manual refresh for successful paths. Fresh mount reads the same transcript.
- Specifically return 202 then fail the very first run GET once. Let the reply
  commit. Require automatic recovery to that one visible reply without a
  second POST, click, navigation or reload. Test late read failure separately.
- Also exercise a genuine second pause (Retry available again for the new
  attempt), terminal failure/cancel, failed readback then successful recovery,
  old poll completing late, and unmount. No invented assistant; no leaked
  stream, timer, stale status or duplicate side effect after settlement.
- Hold B's load while A's rename finishes. B must display B's actual messages,
  never A's, without a second click. Cover late archive, Retry completion,
  late error and A-B-A with distinct generations. An old completion may
  neither blank the active chat nor replace its errors, messages or activity.
  Separately fail B's activity or run-list read with a 503 while session and
  transcript succeed. Show B's messages on the first selection, label the
  missing information unavailable (not empty), and clear that warning after
  successful recovery without displaying A's data.
- Run focused Vitest, full `npm --prefix apps/ade-web run test`, web lint and
  local `tsc -p apps/ade-web/tsconfig.json --noEmit --incremental false`.
  Review the complete journey and any monitor-ownership changes, repair and
  rerun affected checks. This is UI integration with a simulated service,
  not server persistence, real browser or deployment proof.

## B. Make the Mandarin choice contrast runnable offline

Use [the existing kit](../../workflows/evals/hindsight_integration/README.md)
and its casebook, run and reporting contracts. The existing Q01 relevant
and unrelated cases share the same tea preference. Add the missing alternative
request, not another historical replay or a new evaluation system.

1. Keep the starter suite, lock, 12 cases, 15 authored examples, existing
   recordings and default CLI behavior intact. Create an explicitly selected,
   separately versioned and content-bound offline contrast using those two
   exact controls and one new Mandarin request for two options. Keep the
   identical opening ("今天忙了一整天，刚走到茶店门口，"), recipient, shop
   and prior preference. Replace only the decision request (including the
   no-more-choices clause) with "想自己选。你给我两个不同的选择吧。"
   Do not add a new taste, constraint or recipient. The usual tea can be one
   option. Assert that controlled difference. Bind the original suite digest
   plus the new case bytes; reject drift, missing IDs or silent fallback. Reuse `Case`,
   `actor_material`, sealed run and report support. Prefer a narrow named
   offline selection in `casebook.py`, `runs.py` and `__main__.py` over copying
   the starter catalog or weakening its five-family check. No new live path.
2. Hold persona, language, relationship scope pattern and scripted user
   history constant; vary the present request. Isolate repeats. The evaluator
   should recognize a decisive usual choice without extra burden, two distinct
   alternatives when asked, and a short unrelated reply without gratuitous
   tea references. No assumed shop stock, rigid answer strings, automatic
   length penalty or keyword grading. Keep acceptable alternatives, unknowns
   and failure examples evaluator-only. Review the new case before freezing.
3. Document and actually run the opt-in rehearsal in a new ignored output
   location, two repeats per case. Verify all six slots through prepare,
   actor export, scripted capture, reload and report using the existing
   offline primitives. Confirm the actor sees only intended dialogue/scope,
   not rubrics or other answers. Check positive and misleading authored
   examples against each contrast in a short evaluator note, not as generated
   behavior. Report grounding, conversational judgment and character fidelity
   separately. Scripted examples are not human reviews or observed results.
4. Test selection, input equality apart from the prompt, leakage, distinct
   requests, tamper rejection, no network, live-mode refusal and unchanged
   starter validation/default rehearsal. Run focused tests then the offline
   kit tests and Ruff on changed Python. Prefer `uv run --offline --no-sync`;
   equivalent compatible installed tools are fine. Record actual commands.
   If the exercise cannot be reproduced with tracked inputs and the documented
   command, B is incomplete.

## Direction, permissions and closeout

- Forecast after kickoff: 3-6 hours total (A 1.5-3, B 1-2, final checks,
  repairs and closeout 0.5-1), assuming installed dependencies and stable
  HTTP contracts. No imposed time cap, overnight minimum, scheduled job or
  promised wake time. Finish once verified; report external waiting separately.
- After explicit execution kickoff the director can choose models/effort,
  use scoped Codex tasks, make ordinary technical decisions, run offline
  checks and repeat repairs. Work serially on the retained checkout by
  default. Use independent read-only review where helpful. At A's evidence
  checkpoint or earlier if the API cannot represent a required state, review
  the direction. Continue covered work after review without further sign-off.
  If A requires an out-of-scope change, preserve evidence and advance B;
  do not present a partial result as both. Likewise isolate any B blocker.
- No Windows work, old plan revival, new worktree, runtime/backend changes,
  prompt/persona or deployment edits, service startup, data resets, live
  providers, external accounts, dependency downloads, CI or human verdicts.
  Use synthetic fixtures and local tools. Preserve other edits; if a conflict
  arises, pause only work that depends on it, report the precise decision
  needed and continue unaffected authorized work on Mac main. Never
  bypass a native confirmation. Do not touch sealed evidence or alter
  historical checks to obtain green results.
- Verify scoped diffs and whitespace, run relevant checks after final repairs,
  inspect artifacts and remove only owned scratch resources. Record failures
  and skips honestly; the full historical Python sweep is already red and is
  not a substitute for focused checks. Follow [ADR 0048](../adr/0048-mainline-development.md)
  for each completed verified iteration: scoped commit, inspect outgoing
  history and manual-only triggers, normal upstream push and verify remote
  identity. No force, unrelated publication, private evidence or Actions.
  Preserve local work and report if publication is blocked. Revert only
  scoped changes by normal forward correction if needed; no live rollback.
- Morning handoff: A and B outcomes separately, the red-to-green evidence,
  command to rehearse the contrast, results and limitations, commit and
  publication status, and any remaining user decision. This is not release
  qualification, a live assessment, or authority to start the next workflow.
