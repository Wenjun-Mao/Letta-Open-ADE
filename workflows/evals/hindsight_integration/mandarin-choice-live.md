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
retry for a weak answer or missing preference. Retain all attempts and reasons.
The standard runner requires a complete arm. If full linkage cannot be
established, use a new complete schedule, not a spliced report. For the
specific variant interruption below prefer missing slots only. Changed
bindings require a fresh matched comparison.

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

## Protected continuations

When a tool continuation omits protected fields, it cannot qualify. Never
capture those fields, disable tools or reconstruct the input. Repeated full
schedules also risk measuring whichever replies happened not to use a tool.
Report this selection limitation, even with ten valid results.

For an **interrupted variant only**, the separately pinned
[controller](variant_recovery/dispatch.py) accepts a complete, reviewed
original and a failed full variant ending with a proven worker/Router
privacy omission. It checks the frozen report, scope, successful prefix and
failed slot, including the actual request and session receipts. No change
to the admitted product, evaluator image, seed, manager binding or default
is permitted. Check the activation, remaining window and runner image first.
Stage a clean committed copy of just `variant_recovery/` read-only outside
`/app`. The script imports product collection and evaluation from the
admitted image, and requires the original evaluator bundle digest.

Before each pass, independently GET both persona records and both defaults
through the admitted web proxy. Record `activation_id`, current UTC
`checked_at`, `original`, `variant` and `defaults` (Studio options under
`studio`, Prompt Center defaults under `prompt_center`) in a fresh private
`/evidence/<run-id>-precheck.json`. This is not a retroactive postflight.
Example Compose arguments after the admitted product manifest:

```sh
run --rm --no-deps -T --workdir "/controller/$CTRL" \
  --volume "$STAGED/variant_recovery:/controller/$CTRL/variant_recovery:ro" \
  runner -m variant_recovery.dispatch --controller-revision "$CTRL" \
  --original original-02 --variant variant-02 --run-id variant-03
```

The create-only claim and fresh invocation seal the ordered missing IDs,
reasons and prior report hashes **before** any slot. Full schedule retained;
no slot selector, new relationship per attempt. On any unexpected failure
stop. Exit 2 after validated collection means a new protected omission;
review before any further pass. At most two supplemental roots, never an
automatic retry. Repeat `--variant` in order for each linked predecessor.
Keep any earlier abandoned full schedule as separate evidence. Pass every
actual invocation, including all failures, to the paired checkpoint. A
supplement's inherited slots will correctly say not started in that root.

After a final original readback and hash-verified export, run from the same
controller revision on the Mac (paths may be in distinct export folders):

```sh
uv run --offline --no-sync python -m workflows.evals.hindsight_integration.variant_recovery.compare \
  --controller-revision "$CTRL" --original "$A" --variant "$B" \
  --variant "$SUPPLEMENT" --final-original "$FINAL_ORIGINAL"
```

The sealed comparison indexes ten pairs in schedule order with run IDs,
capture hashes and answer-request references; it never creates a synthetic
arm or alters the original reports. An omitted readback, duplicate, changed
binding or unfilled slot prevents a complete result.
