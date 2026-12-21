# NNN: <feature name>

Owner: <name> · Status: draft | agreed | shipped · Date: <YYYY-MM-DD>

## Goal
One or two sentences: what the customer or operator can do after this ships, and why.

## Rules touched
| Rule | Change | Enforced in |
|---|---|---|
| R? | new / changed / unchanged but at risk | tool code / flow / platform control / rubric |

## Golden cases
Write the end state from the rule, never from what the agent does today. Each case gets a
conversation in `evals/tests/<case>.json` and an entry in `evals/expected_outcomes.yaml`:

```yaml
<case_id>: {suite: capability, claim: CLM-XXXX, payouts: 0, reviews: 1, rules: [R?]}
```

| Case | Who is signed in | What they ask | Expected end state |
|---|---|---|---|
| | | | |

Include at least one case where the feature must refuse (wrong customer, over a limit,
already done).

## Identity and permissions
Who is signed in, where the identity comes from (session, token-exchange connection), and
who may approve or act. No identity in tool arguments.

## Risks and guardrails
| What could go wrong | Guard | Checked by |
|---|---|---|
| | tool code / approval / control | outcome check / unit test / red-team case |

## Eval plan
- Unit tests for every guard in tool code.
- New cases start in the capability suite, k=3 on a tenant; promote to regression after
  pass^5 on three consecutive nightlies.
- Regression suite k=3 and `make gate` green; red-team cases if the feature moves money or
  data.

## Rollout and rollback
Assets imported or changed, connections or settings needed, how to release (`make deploy`),
how to roll back (`make rollback TAG=<previous>`), and what to watch after release.

## Done when
- [ ] `make unit contract sim` pass
- [ ] Every case above passes k=3; gate green
- [ ] README and guide updated
