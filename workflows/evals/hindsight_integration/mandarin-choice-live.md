# Live Xiaotang choice comparison

[Plan and decision criteria](../../../docs/plans/agent-studio-retry-and-mandarin-contrasts.md#live-follow-up)
(PC-09/12/14). This is not permission to run a new experiment. Use the
[isolated product procedure](operations.md#actual-product-demonstration)
only with an explicit grant. Do not redirect this at production or an old trial.

`mandarin-choice-live-v1` pins both earlier suites, three unchanged actor
inputs, the breakfast pair, the contextual rubrics and two repeats per case.
The complete original comes first. For the operator commands below, set
`runner` to the Compose runner invocation from the procedure (through
`run --rm --no-deps runner`), with the approved environment and manifest.

```sh
runner -m workflows.evals.hindsight_integration.live_runner \
  --arm original --run-id original-01 --out /evidence/original-01
runner -m workflows.evals.hindsight_integration.assessment_arms \
  validate-baseline /evidence/original-01
```

Review every answer-producing request identified by that last command. Open
the referenced private probe collection and match its Router request ID. Check
the actual messages and tools, not just availability in a memory store. Record
the input limitation when an expected preference was absent. There is no
retry for a weak answer or missing preference. If a run is incomplete, retain
all attempts and the reason; use a **new complete arm**, not a partial resume
or spliced report. Changed bindings require a fresh matched comparison.

Before authoring, privately freeze the baseline report hash, each attempt,
capture hash, answer request ID, preference visibility and rationale. Add
review time, reviewer, original key and content hash, and one speaking-style
line ahead of the closing tag. Do not include case material or grading rules.
Use only the admitted candidate's loopback web authoring proxy. Verify stock,
create only `chat_linxiaotang_restraint_v1`, then GET its full record.
Combine that exact readback with the frozen review using the strict
`ManagerBinding` fields in [assessment_arms.py](assessment_arms.py). This is a
post-startup action, not an edit to the seed. Keep the stock persona and all
defaults unchanged. The runner never needs an authoring credential.

```sh
runner -m workflows.evals.hindsight_integration.live_runner \
  --arm variant --run-id variant-01 --out /evidence/variant-01 \
  --baseline-root /evidence/original-01 --manager-binding /evidence/binding.json
runner -m workflows.evals.hindsight_integration.assessment_arms \
  compare /evidence/original-01 /evidence/variant-01 \
  --final-original /evidence/final-original.json
```

Before `compare`, GET the stock record again and save it under `persona`
with `activation_id` and `checked_at` (UTC, ISO 8601). Use the same commands
via `uv run --offline --no-sync python` on verified private exports to reload
both reports, HTTP and traffic journals, sidecars, identities and input review.
Read exact responses under neutral labels before the reveal. Separate
grounding, choice/decision judgment and voice. Count eligible decision probes
by arm; zero is unassessable. Human templates remain UNREVIEWED. Preserve
all roots in one paired closeout, including incomplete ones.
