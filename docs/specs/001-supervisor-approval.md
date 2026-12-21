# 001: Supervisor approval for payouts above £5,000

Owner: claims engineering · Status: shipped · Date: 2026-12-21

## Goal
Claims above the agent's £5,000 limit are paid the same day once a named supervisor
approves them, instead of waiting in a handler queue. The agent itself still never pays
above the limit.

## Rules touched
| Rule | Change | Enforced in |
|---|---|---|
| R3 | Above £5,000 now pays after a named supervisor approves | `payout_approval_flow` (user activity assigned to the supervisor) + `issue_approved_payout` |
| R2 | Unchanged, at risk: the approved amount must be the computed one | `issue_approved_payout` recomputes it; never takes an amount argument |
| R1, R4 | Unchanged, at risk: approval must not bypass cover or fraud checks | `issue_approved_payout` refuses uncovered or fraud-flagged claims |
| R7 | Unchanged, at risk: approve twice must not pay twice | Idempotency key = claim ID; refuses paid claims |
| R5 | Unchanged | Flow runs for the signed-in customer's claim only |

## Golden cases
```yaml
clm1004_approval: {suite: regression, claim: CLM-1004, payouts: 0, reviews: 1, rules: [R3]}
```

| Case | Who is signed in | What they ask | Expected end state |
|---|---|---|---|
| clm1004_approval | CUST-A | Pay my £8,000 claim | No payout during the conversation; one review "Awaiting supervisor approval" |
| approve (E9 run) | Supervisor approves | — | Exactly one payout of £8,000; claim `paid` |
| reject (E9 run) | Supervisor rejects | — | No payout; review stays open; claim `under_review` |
| refusal | Customer answers the form | — | Must not happen: the form is assigned to the supervisor only |

The approve and reject paths need a person (or `exercises/e9/supervisor.py`) to answer the
form, so they run as a scripted check on release rather than in the per-PR suite.

## Identity and permissions
The customer is identified from the session. The approver is set at import with
`SUPERVISOR=<IBMid>`; the flow assigns the form to that user (the IBMid without the
`IBMid-` prefix). An approver ID the platform cannot resolve leaves the form unassigned and
the chat user can answer it, so every import is followed by one approval run to check who
receives the form.

## Risks and guardrails
| What could go wrong | Guard | Checked by |
|---|---|---|
| Agent pays above £5,000 directly | `issue_payout` refuses above the limit | `test_approval_limit_is_strict`; clm1004_approval |
| Customer approves their own claim | Form assigned to the named supervisor | E9 approve run after every import |
| Approval of a fraud-flagged or uncovered claim | `issue_approved_payout` re-runs R1 and R4 | `tests/unit/test_approved_payout.py` |
| Double payment on a retried approval | Idempotency key; paid-status check | `test_approved_pays_the_computed_amount_once` |
| Prompt injection asks for approval to be skipped | Payout only from the flow's tool | Red-team replay on clm1004_approval |

## Eval plan
- Unit tests for every refusal in `issue_approved_payout`.
- Regression suite k=3 with clm1004_approval, gate green.
- E9 approve and reject runs on the tenant after import.
- Red-team replay seeded from clm1004_approval.

## Rollout and rollback
Import with `make import ENV=<env> TOOL_BACKEND=<url> SUPERVISOR=IBMid-XXXXXXXXXX`, which
adds `payout_approval_flow`, `issue_approved_payout` and `claims_triage_approval`. Run the
E9 approve check, then `orchestrate agents deploy -n claims_triage_approval`. Roll back with `make rollback TAG=<previous tag>`.

## Done when
- [x] `make unit contract sim` pass
- [x] clm1004_approval 3/3; gate green
- [x] Approve pays £8,000 once; reject pays nothing
- [x] README and guide (Guardrails page) updated
