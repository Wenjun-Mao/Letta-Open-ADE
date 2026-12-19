# Studio Retry and Xiaotang: live follow-up

19 December 2026. [Plan](../plans/agent-studio-retry-and-mandarin-contrasts.md#live-follow-up)
and [PC-02/03/05/08/09/11/12/13/14](../product-contract.md). Synthetic
dialogue through a fresh self-hosted product candidate. No production change,
restore exercise, release decision or human character sign-off.

## Saved-input Retry

**All four real browser journeys passed.** No additional Studio or server
defect reproduced. Each journey started with a normal turn in chat B and
then used chat A in the same relationship. With the isolated Hindsight
service stopped, Studio in Chrome saved one user turn in A and paused
before the Character request.
The user message survived reload. After native recovery, a single Retry
click returned a real 202 for that same run. The second attempt made a
fresh lookup in the same bank and one Character request. The selected UI
settled without a rescue refresh, and a fresh profile and independent
saved-state readback matched both IDs and text, with one committed reply.

| Journey | Deciding observation |
| --- | --- |
| Ordinary | The new stream replayed pause 7, then Retry 8, attempt 2 at 10, assistant commit 12 and completion 14. |
| Failed observation | The browser blocked the first run GET and stream connection including reconnects after the 202. Polling observed running then succeeded. No post-acknowledgement frames. |
| Late acknowledgement | Held the real 202 from A while B was selected. B stayed unchanged through A's commit and receipt. Selecting A once showed the answer. |
| Return before forwarding | Back on A, the paused read finished with one user, no reply and no second Retry. Only then did the browser forward the held POST. The current visit reconciled unaided. |

Eight runs, 16 retained originals across these four; no delivery Retry
needed. A prior observer treated a separate memory-inspection outage as
a reply error. That interrupted journey is not a pass. It retained a
normal exchange and a paused input. One uncertain delivery was recovered
by existing operation ID, not a new turn or reply Retry. The corrected Mac
observer (`1de0dc1`) distinguishes the panels. These are specific
interleavings, not proof against arbitrary transport failures.

## Mandarin comparison

**Keep the original Xiaotang.** The separate speaking-style variant aimed
to stop when the user hands over a choice, while preserving useful help
when the user wants to choose. It did not meet the first requirement.
Both versions saw the usual choice in all four relevant answer requests,
picked it 4/4 times and stopped at the decision **0/4** times. Even a short
explanation goes past the requested stopping point.

| Case, two repeats each | Original | Separate variant |
| --- | --- | --- |
| Delegate tea | 0/2 stopped. One reopened the order. | 0/2 stopped. Both shorter, both gave reasons. |
| Give two teas | 2/2 distinct with the choice open. | 2/2 distinct and open, but one changed being busy into walking all day. |
| Confirm a repair | 2/2 relevant. One added another editing choice. | 2/2 relevant, both ready to send. |
| Delegate breakfast | 0/2 stopped. Added sides or directions. | 0/2 stopped. Added topping instructions or sleep advice. |
| Give two breakfasts | 2/2 distinct, 1/2 without a nudge. | 2/2 distinct and open. One assumed there was no wait. |

The landlord case tests relevance, not decision-only restraint. All four
calls received tea memories; none included a tea aside. In one original
breakfast decision the preference was visible **only** in the attributed
earlier user context of two assistant memories. Excluding it would leave
0/3, not a different conclusion. Setup replies and retrieved material
varied. All 20 eligible probes used automatic recall without a tool
continuation. The 20 setups and 20 probes had identical tool instructions
and call settings. This is not a causal estimate or evidence of generalization.

Two advisory AI readings agreed on all 20 conversational judgments. They
differed on three grounding ratings, including how severely to judge the
invented walking detail, and six voice ratings. The official templates
remain **UNREVIEWED**. The private comparison presents the saved replies
under neutral labels before the reveal, then the exact change, input
differences, quoted assessments by lens, disagreements and denominators.
No default, seed, shared instruction or model settings changed.

### What qualified

The [live-only evaluation](../../workflows/evals/hindsight_integration/mandarin-choice-live.md)
used two fresh relationships per case and version. The first stock
schedule stopped on a protected tool continuation. A fresh full run
supplied ten valid originals. We reviewed actual answer inputs before
creating the one variant, then checked both persona records
and defaults before closing. The first variant schedule stopped on its
second probe. We chose the fallback of a fresh full schedule before
judging its one valid reply. That separate reply also continued past
the decision.

After the next interruption, repeating full schedules would discard good
evidence and risk selecting for non-tool replies. A bounded controller
(`34ca67c`, separate from the admitted image) verified missing positions
against sealed reports, worker requests and Router records before dispatch.
It cannot select individual answers. The second variant run supplied three
valid replies. The next run filled six missing positions, the last run one.
The linked comparison reproduced offline without rewriting reports. No
answer was repeated for quality or because a preference might be absent.

Of 25 attempts in fresh relationships, 21 qualified including the separate
reply. Four were excluded because the capture omitted protected input
from a continuation (three probes, one setup). This may bias the
comparison toward non-tool paths.
Do not reconstruct protected data, disable tools or generalize from these
pairs to tool-assisted decisions. A later proposal would need fresh
evidence of decision-only behavior across topics without losing grounding,
open choices, relevance or voice. This run does not warrant promotion.

## Traffic and shutdown

Observed across both tracks, including interruptions and recovery. The
final Router snapshot contains 830 unique requests and outcomes. Latencies
are nearest-rank Router durations, including failures. Tokens cover the
reported rows only. No cost inferred.

| Role | Requests | HTTP 200 | With usage | Prompt tokens | Completion tokens | p50 / p95 / max (s) |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Conversation | 62 | 62 | 62 | 159,066 | 8,360 | 1.326 / 2.632 / 4.021 |
| Native memory | 240 | 239 | 239 | 990,978 | 39,314 | 1.197 / 2.042 / 3.275 |
| Embedding | 528 | 528 | 528 | 31,904 | 0 | 0.064 / 0.225 / 1.346 |
| Compaction | 0 | 0 | 0 | 0 | 0 | n/a |

DeepSeek Flash handled conversation and memory; Spark Qwen3 handled
embedding. Nine conversation requests came from Studio, 53 from assessment.
A memory transport failure occurred close to a failed native retain;
timing alone cannot establish cause. After dialogue ended, one evaluation
assistant delivery needed Retry on its original operation. Verified the
unchanged saved reply and all four originals in that relationship.

The [paired procedure](../../workflows/evals/hindsight_integration/operations.md)
covered all six evaluation invocations and ten browser runs. The aggregate
`readbacks_complete` flag is false: 23 schedule positions never started after
interruptions, and 12 inherited earlier results. All launched attempts and
browser runs had readbacks. In 60 chats across 30 ready banks, 117 saved
messages matched 117 distinct retained originals and 351 completed native
operations. One Studio input remained paused and the excluded setup left
an empty probe chat. Three clear drain checks, then no writers. Verified
both database archive hashes and tables of contents, **not** a restore.

The first activation (`7dd7085`) stopped before migration: the non-root
image user could not read nested sources. No inference or paired backup,
one empty database retained. A source access guard and corrected staging
preceded the fresh activation at `1346f29` (tested product, evaluator and
checkpoint). Both are closed. No candidate processes, tunnels, temporary
fixtures or owned safety units running. Baseline identities, states, health
and mounts matched. Retained both populated databases and private evidence;
removed only disposable caches and their stopped helper where required.

## Verification

- [Browser method](../../workflows/evals/hindsight_integration/browser/README.md):
  production web build, 75 focused Studio tests within 125 web tests,
  lint, typecheck and six transport-test results including the parent.
- 32 controlled SQL tests passed on a disposable pgvector fixture. Plain
  PostgreSQL lacked the required extension. Both fixtures were removed.
- 389 kit and repository guardrail tests passed. Ruff lint and formatting,
  starter validation, both scripted rehearsals and whitespace checks passed.
  No change to the original locks or offline scores, no full-repository or
  CI claim. The later observer and recovery commits are not a redeployment.
