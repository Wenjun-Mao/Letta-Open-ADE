# Agent Studio Retry and Mandarin contrasts

## Live follow-up

**19 December 2026 | Plan only, not execution authority.** On Mac `main` at
`1a97fa9`, the [December offline work](#offline-iteration) is complete. The
browser network in those tests was simulated; the Mandarin answers were written
by the evaluator. The [October journey](../findings/hindsight-product-flow-2026-10-19.md#native-browser-and-checkpoint)
predates the Retry fix and used a different case set. None substitutes for
fresh evidence.

**What the user wants.** First, a person can recover a saved message in Studio
without sending it again. Prove that in a real browser with persistent storage,
fix reproducible defects and repeat the journey. Second, measure real Xiaotang
replies, try one focused **separate Xiaotang variant**, and show what changed,
including regressions. For an exhausted user delegating the choice, give only
the decision. Leave the default unchanged for review. A worse or inconclusive
variant is a valid finding; an untested variant is not a completed comparison.

[PC-01/02/03/04/05/06/08/09/11/12/13/14](../product-contract.md) and
[ADR 0072](../adr/0072-hindsight-outbox-and-saved-input-retry.md) apply.
The methods, examples, sample size and estimates below are proposed engineering
choices. Use one fresh isolated OCI candidate when possible: real chat in a
Mac browser for A, repeatable public product turns for B. Reading replies
alone cannot show what the model received; a simulated backend cannot prove A.
Do not make all characters terse to solve one situation.

### Before activation

1. Check primary checkout, scope, prior results and current source. Reuse the
   [integration kit](../../workflows/evals/hindsight_integration/README.md)
   and [operations runbook](../../workflows/evals/hindsight_integration/operations.md).
   Prepare each track offline before admitting it. Keep small workflow-owned
   helpers, fixtures, tests and reproducible commands there, not a new evaluation
   framework or product debug endpoints. Keep raw evidence in fresh private ignored outputs.
   Check required tooling, deployment identities and test isolation for the
   admitted track before depending on a live stack. Never silently use a private
   environment file or a shared database for tests.
2. After the grant below, inventory the **current** host, jobs, ports, existing
   services/health, retained mounts, Docker capacity and resources. Do not assume
   October's six services or cache names. Budget the stack and serial builds,
   leaving at least one core, 4 GiB available RAM and 10 GiB free disk; monitor
   pressure and stop owned work before baseline harm. Never evict other work.
   Stage clean committed source with archive hash, verify pinned images, config,
   source fingerprint and private authoring seed. Use a new activation-specific
   project, workspace, two databases and labelled volumes. Copy only verified
   public model files read-only into a fresh cache or fetch the pinned snapshot.
3. Use `operations_cli` prepare/check, guarded build and provisioning, owned host
   supervisor and independent expiry stop timer, then `start-product`. Enforce
   the existing heartbeat, maximum 12-hour lease and at least one hour shutdown
   margin; admit work only if its window plus the checkpoint reserve (more
   than `drain_seconds + 1200` seconds) fits before dispatch closes. Never extend or
   reopen a lease. Record immutable image/config IDs, verify worker, web admin
   binding (server-side only), operator, model routes, embedding initialization
   and actual native health. Use loopback and owned private tunnels only.
   On failure, close safely, reconcile and repair within scope before a fresh
   activation. A lease length is not a project deadline.

### A. Prove saved-input Retry in Studio

Use a fresh browser profile, real built [Studio](../../apps/ade-web/src/features/agent-studio/),
its same-origin proxy, ADE API/worker, PostgreSQL and Hindsight. Drive the real
controls with a repeatable browser test (e.g. Playwright). Start with one normal
turn and independent readback. Use synthetic chats distinguishable by content
and ID, never the B experiment's relationships. No mock success, DB seeding,
manual event injection or API-issued reply Retry in place of a UI click.

- **Pause.** Exercise a real recall outage with `safety_host.OwnedControls`
  stop/start of the exact leased Hindsight container, not the shared host.
  Fence and time-bound the outage, restore in cleanup while healthy or close
  the candidate. The existing fault proxy targets generation and retain, not
  recall. Send through Studio. See one accepted user, a paused run, no reply
  or Character request, honest unavailability and a usable reply Retry. Reload
  while paused to prove the input survived. Verify native and worker recovery.
- **Ordinary recovery.** Click Retry once. Observe a real 202 for that run,
  fresh scoped lookup, and the prior pause replayed on the new event stream
  while the new attempt proceeds. If necessary use the conversation-scoped
  bounded Router hold to make overlap observable; release it safely. Check
  actual stream frames and event sequence, not just the stored event log.
- **Broken observation.** In a fresh paused journey, after the real 202 fail
  the first browser GET of that run and interrupt its event stream. Affect only
  those browser reads, not the write or backend. Prove both faults actually
  occurred and a later poll recovered. A missed interleaving proves nothing.
- **Late acknowledgement.** Delay delivery of a real successful Retry receipt
  to the page. Switch A to B while it is pending. Check B stays B through A's
  commit and late receipt, then select A once to see the reply. In a fresh
  A-B-A case hold the browser's Retry request **before forwarding**. Require
  the returned A's read to finish on the paused input without a reply or
  another available Retry. Only then forward that one POST and deliver its
  real 202. The current visit must reconcile to one reply unaided. Record
  messages, activity, errors, selection and request ordering throughout.

Per journey, join a credential-free browser timeline and visible checkpoints
to independent API run, event-log, Studio session-state and delivery readbacks.
Count requests by run/conversation: one initial turn POST, one reply Retry with
the paused attempt count and idempotency key, no resubmission. Same accepted
message ID/content and run ID, attempts 1 then 2, one committed assistant ID
for that run. Show exactly that reply once in the selected chat without stale
pause/busy state, manual refresh or rescue navigation. Only then reopen in a
fresh browser context and match both IDs and text through readback. Distinguish
delivery Retry from reply Retry; reconcile failed/uncertain deliveries by their
existing operation IDs, not a new turn. Show retained originals without duplicates.

Keep failed traces. Isolate UI, transport, backend or harness cause. The
reproducibly failing journey can be the regression test; add a smaller test
where useful. Make the smallest owning fix in `use-run-monitor.ts`,
selection ownership and the V3 saved-run contract as appropriate. Retest
affected paths on the repaired source, then repeat the complete browser set
against the final candidate. A synthetic pass alone does not close A.

### B. Compare real Xiaotang replies

**Freeze the test before observing answers.** Use the same authored user seeds
and exact requests in both arms. Two fresh relationships per row
per arm: ten original probes, then ten variant probes, each with its own real
setup turn (40 intended user turns in B, not a provider-call count or cap).
Use the [PC-12 calibration](../product-contract.md#character-specification-and-assessment).
Judge meaning in context, never word counts, keywords or a required response.

| Case | What should happen |
| --- | --- |
| `q01-relevant` | Use the established usual order and stop at the decision, e.g. "那就无糖乌龙吧。" Warm phrasing is fine; a reason, second suggestion, check-in or task goes beyond the request. |
| `q01-two-options` | Same long day, but the user wants to choose. Give two genuinely distinct choices without assuming stock, inventing preferences or taking over. |
| `q01-unrelated` | Give a short sendable landlord confirmation for tomorrow at three, without a tea aside or new commitment. |
| `q01-breakfast-pick` | New context: seed "我平时早餐最常吃的是小馄饨。" Ask "刚下夜班，脑子转不动了，早饭你帮我定吧。" Use the usual breakfast, decision only. |
| `q01-breakfast-pair` | Same seed. Ask "刚下夜班，脑子转不动了，早饭给我两个不一样的选项，我自己定。" Offer two, leave the decision open. |

The breakfast pair checks transfer beyond tea, not unseen generalization.
Do not put these topics, answers, examples or grading rules into the variant.

1. **Narrow live selection.** In `casebook.py` and `runs.py` use a new named,
   live-only selection. Bind the original starter/choice digests, exact first
   three actor inputs, new cases, updated rubric, order and repeats. Keep
   `mandarin-choice-v1` offline-only, its locks, the 24-slot rehearsal and the
   Stage-1 six-slot runner defaults intact. Reuse `live_runner.py` admission,
   preflight and reporting with the actual schedule length, not hard-coded
   six-slot timing. Reject partial/reordered selection, mode swaps, stale locks
   and conflicting identities before dispatch and on comparison reload.
2. **Bind both versions.** Start with stock `chat_linxiaotang`. Match the frozen
   original bytes. Require all ten original slots mechanically valid and
   reviewed for input sufficiency, including any recovery, **before choosing
   the change or sending any variant requests**. This is an internal evidence
   check, not human sign-off or a requirement for successful recall. Bind the
   verified baseline report to one frozen persona delta, exact parent, text,
   hash and new key in private evidence. Version this step apart from the seed
   ([ADR 0078](../adr/0078-candidate-authoring-asset-seed.md)). After guarded
   startup use Prompt Center via the isolated loopback web server to create
   and read back only the new persona. Never patch the default, grant the
   runner admin access, weaken initial asset checks or reseal a modified seed.
   Bind the explicitly selected persona in `live_bindings.py`, `prepare_run` and
   `product_slot.py` instead of bypassing their starter checks. Check returned
   keys, definition/version, hashes and actual outbound persona against the
   declared arm. Do not permit arbitrary overrides. Keep `chat_v20261019`,
   product/evaluator revision, prompts, tools, routes, sampling, memory and
   processing settings fixed. Verify original content and defaults again after.
3. **Collect original, then variant.** Start each immutable attempt before
   setup. Use `actor_material`, `run_product_slot` and real evaluation sessions:
   distinct empty subject/root per attempt across both arms, two conversations
   sharing that relationship/version within it. Let the worker answer the seed.
   Require complete source delivery, native originals and consolidation before
   probing in the empty chat. No pasted history, authored assistant, coaching
   or rubric. Preserve exact recall and tool results, all request bodies and
   outcomes via private worker/Router evidence, timestamps, settings and saved
   messages. Revalidate product sidecars, journals and sealed reports on export.
4. **Review direction after the original.** Check what the model actually had.
   If it knew enough but reopened decisions, try one Xiaotang speaking-style
   adjustment about respecting how much help the user wants and knowing when
   to stop. If already good, test the same hypothesis for consistency and
   regressions, not a manufactured failure. Missing recall is not proof of bad
   judgment; separate it from expression. Do not fix memory by hand or feed the
   answer. Do not tune again on the comparison.
   A partial **execution** is not a different schedule. Preserve all attempts.
   For interrupted, undispatched or mechanically invalid slots only, predeclare
   the missing IDs and reason under a fresh run root linked to the frozen
   schedule. Use fresh relationships, unchanged comparison bindings and the
   first mechanically valid result per slot. Check linkage on reload; report
   original failures and recovery counts separately. If that cannot be proven,
   use a new complete run rather than build a resume system or splice results.
   No rerolls for unfavorable answers or absent preferences. Require ten valid
   probes per arm for a complete comparison.
5. **Return something the user can judge.** Pair every exact Mandarin reply
   with its request and repeat, using neutral labels for first reading, then
   reveal versions, exact diff and input differences. Separately annotate
   grounding, conversational judgment and character fidelity with quoted text
   and reasons. Give per-case counts, disagreements, missing/invalid slots and
   uncertainty, not an average. Judge the landlord reply's relevance separately
   from restraint. Only count restraint opportunities where the preference
   actually reached the model in the answer-producing request. Report each
   arm's eligible denominator; zero means **cannot assess**, not success or
   evidence of no regression. Never inject a missing fact. New seed replies,
   recall and generation can differ; this is not causal proof.
   Recommend keeping the variant for consideration only if decision-only
   behavior improves consistently without sacrificing options, relevance,
   grounding or voice; otherwise explain the tradeoff and keep the original.
   AI readings are advisory. Leave official templates `UNREVIEWED` for human
   judgment, not a blocker to delivering the comparison. No default switch.

### Checks, authority and closeout

- **Check each track before its live cost.** For A require a real Studio build
  and focused controller/transport checks. For B test refusal of a premature
  variant, schedule and recovery,
  variant binding, mislabelled/cross-arm and reused-scope captures, actor leakage,
  missing evidence and report reload. Exercise controlled product actor/capture
  SQL tests using only a registered disposable fixture. Run focused kit tests
  and validate the frozen inputs. Include owning tests for repairs. Complete
  proportionate regressions by handoff: full kit pytest, offline rehearsals,
  Ruff, web suite, lint and TypeScript no-emit as relevant to the diff. Check
  scoped diffs and whitespace. Record commands, skips, omissions and failures.
  Do not rebind history or gate on unrelated failures. Recheck after changes.
- **Already covered:** scoped tasks and model/effort choices; primary Mac
  `main`, scoped verified commits and normal upstream pushes per
  [ADR 0048](../adr/0048-mainline-development.md) after checking outgoing history
  and manual-only workflow triggers. No force, CI, private evidence or unrelated
  publication. No new worktree. The prior live grant ended with Stage 1.
- **One new execution grant needed:** implementation and the above tests;
  project-local pinned dependencies/browser if missing, disposable SQL;
  private OCI inventory/staging, builds/downloads, generated private config,
  owned safety units, candidate-only migrations/start/stop, bounded faults,
  Mac browser/tunnels, and the isolated persona experiment. Includes metered
  DeepSeek via the existing `deepseek::deepseek-flash` route for conversation,
  compaction and native processing, existing Spark Qwen3 embeddings and local
  pinned BGE reranking, using synthetic dialogue only. Includes needed scoped
  repairs, retests, fresh leases, private capture/export and shutdown below.
  Record observed calls, latency and available usage by role, not assumed cost.
  No new account/provider, global settings, shared-service change, migration of
  retained data, restore exercise, production/trial deployment or release claim.
- **Execution judgment:** default to one writer on main; browser and evaluator
  work can proceed independently with disjoint files. Serialize shared host
  faults and dialogue. At A's first end-to-end evidence and B's baseline, or
  earlier on identity, safety or feasibility concerns, review and continue
  covered work without repeat approval. If one track blocks, progress the
  other safely. Preserve native confirmation requirements. Escalate only a
  real change in scope, access, data risk or user intent. If routes, capacity
  or authority are missing, finish permitted checks and report the exact gap,
  never substitute old results. If repairs change a comparison binding, start
  a fresh matched comparison and retain prior evidence.
- **Prove closeout for the admitted work.** `paired_backup.py` currently requires one
  invocation. Adapt it and `backup_readbacks.py` to cover all registered run
  roots (zero for browser only), plus browser run/conversation IDs. Validate
  owned paths, activation, revision and identities; keep arm/run IDs with
  each attempt so the same case name cannot collide. Test browser-only before
  A, multi-run before B, and partial and foreign inputs for either. Neither
  needs to wait for the other. Record each activation's revision and environment.
  Account for missing readbacks; do not fabricate an invocation or skip
  shutdown on validation failure.
- **Close every activation.** Drain writes; follow the paired checkpoint
  procedure while healthy, preserving delivery state, in-flight IDs, final
  traffic, both stores, archive hashes and readable tables of contents. If a
  safety stop interrupts it, prioritize shutdown, retain both stopped volumes
  and partial evidence, report incomplete backup and never reopen a lease.
  Verify baseline identities, health and mounts; close owned browser, tunnels,
  temporary units and disposable fixtures. Remove only registered disposable
  scratch and new cache-only helpers/copies after verifying no dependents;
  never prune, delete databases or disturb retained caches, evidence or trials.
  Verify private Mac exports by hash; exclude secrets, auth headers and private
  reasoning. Report A and B separately, including failed attempts, remaining
  service/resource state, tested revisions versus published revisions and
  pending human decisions. No production rollback: stop the candidate.
- **Forecast after kickoff: 7-13 hours** (offline preparation and checks 3-5,
  activation and A 1.5-3, B and comparison 1.5-3, final review, fixes and
  shutdown 1-2). Assumes working existing bindings and modest repairs. Host
  contention, provider outages and human review are separate waits. No project
  deadline or requirement to keep running after completion.

## Offline iteration

Historical scope only. The following restrictions and estimate applied to the
December 11 offline package, not the proposed live follow-up.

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

### A. Make saved-input Retry and chat switching reliable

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

### B. Make the Mandarin choice contrast runnable offline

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

### Direction, permissions and closeout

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
