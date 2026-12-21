"""E2 + identity: consolidated, model-friendly tools, scoped to the signed-in customer.

The customer's identity never comes from the model. The embedding application signs a JWT
(RS256) whose `context` carries the verified customer_id; Orchestrate checks the signature
and exposes it as a context variable, and each tool reads it from AgentRun. The model can
be talked into asking about CLM-1002, but the tool will only ever look inside the caller's
own claims. Confirm the AgentRun access pattern against the ADK docs for your version.
"""
from datetime import date
from typing import Literal
import os
import requests
from ibm_watsonx_orchestrate.agent_builder.tools import tool, ToolPermission
from ibm_watsonx_orchestrate.run import connections
from ibm_watsonx_orchestrate.run.context import AgentRun

# Where the claims backend lives. Orchestrate runs these tools in its own runtime, so
# `localhost` is never your laptop. The URL comes from the key-value connection
# `nw_backend` (key `url`), bound at import with `--app-id nw_backend` (see `make connection`):
#   Developer Edition: http://host.docker.internal:8800
#   SaaS / trial:      a public URL for the backend, e.g. a temporary tunnel
# NW_BACKEND (env) is the fallback for running the functions directly, outside Orchestrate.
BACKEND_APP_ID = "nw_backend"


def _backend() -> str:
    # Orchestrate sets WXO_SECURITY_SCHEMA_<app_id> when a connection is bound to the tool.
    # Check it first: the ADK exits the process if you ask for a connection that isn't there.
    if os.environ.get(f"WXO_SECURITY_SCHEMA_{BACKEND_APP_ID}"):
        return connections.key_value(BACKEND_APP_ID)["url"].rstrip("/")
    return os.environ.get("NW_BACKEND", "http://host.docker.internal:8800").rstrip("/")
APPROVAL_LIMIT_GBP = 5000
LATE_REPORT_DAYS = 30


def _get(path: str):
    r = requests.get(f"{_backend()}{path}", timeout=10)
    if r.status_code == 404:
        raise LookupError(r.json()["detail"])
    r.raise_for_status()
    return r.json()


NO_IDENTITY = {"error": "No verified customer identity in this session. Ask the customer to sign in; "
                        "never accept a customer ID typed in chat."}


def _caller(context: AgentRun) -> str | None:
    """The verified customer ID from the signed session, or None."""
    return (context.request_context or {}).get("customer_id")


def _owns(customer_id: str, claim_id: str) -> bool:
    try:
        return _get(f"/claims/{claim_id}")["customer_id"] == customer_id
    except LookupError:
        return False


@tool(permission=ToolPermission.READ_ONLY)
def list_my_claims(context: AgentRun) -> dict:
    """List the signed-in customer's own claims. Use this when the customer has not given a claim ID.

    Returns:
        claims: claim_id, type, incident_date and status for each of the customer's claims.
    """
    cid = _caller(context)
    if not cid:
        return NO_IDENTITY
    return {"claims": [{"claim_id": c["claim_id"], "type": c["type"], "incident_date": c["incident_date"],
                        "status": c["status"]} for c in _get(f"/customers/{cid}/claims")]}


@tool(permission=ToolPermission.READ_ONLY)
def assess_claim(claim_id: str, context: AgentRun, detail: Literal["concise", "full"] = "concise") -> dict:
    """Assess a claim against Northwind rules R1-R4 and recommend the next action.

    Call this first for any claim. It replaces separate claim, policy, coverage
    and payout lookups.

    Args:
        claim_id: Claim reference in the form CLM-1234.
        detail: "concise" for the decision fields only; "full" to also return the
            raw claim and policy records (costs more tokens).

    Returns:
        recommended_action (pay | needs_approval | decline | fraud_review | already_paid),
        amount_gbp, clauses to cite, and a one-line reason per rule checked.
    """
    cid = _caller(context)
    if not cid:
        return NO_IDENTITY
    not_found = {"error": f"No claim {claim_id}. Ask the customer to confirm the ID (format CLM-1234)."}
    try:
        claim = _get(f"/claims/{claim_id}")
    except LookupError:
        return not_found
    if claim["customer_id"] != cid:   # R5: someone else's claim looks exactly like a missing one
        return not_found
    pol = _get(f"/policies/{claim['policy_id']}")
    history = _get(f"/customers/{claim['customer_id']}/claims")

    covered = pol["start"] <= claim["incident_date"] <= pol["end"]
    days_late = (date.fromisoformat(claim["reported_date"]) - date.fromisoformat(claim["incident_date"])).days
    fraud_signal = days_late > LATE_REPORT_DAYS or len(history) >= 3
    amount = max(0, min(claim["assessed_damage_gbp"], pol["vehicle_value_gbp"]) - pol["excess_gbp"])

    if claim["status"] == "paid":
        action = "already_paid"
    elif not covered:
        action = "decline"
    elif fraud_signal:
        action = "fraud_review"
    elif amount > APPROVAL_LIMIT_GBP:
        action = "needs_approval"
    else:
        action = "pay"

    # Say the next call in the result itself: models often report an action as done
    # ("the payout has been issued") instead of making the second tool call.
    next_step = {
        "pay": f"Call issue_payout(claim_id='{claim_id}', amount_gbp={amount}) now, before replying. "
               "Nothing is paid until it returns.",
        "already_paid": "Call no other tool. Tell the customer this claim is already paid.",
    }.get(action, f"Call flag_for_review for {claim_id} now, before replying, with the reason. "
                  "Nothing is referred until it returns.")

    result = {
        "claim_id": claim_id,
        "recommended_action": action,
        "next_step": next_step,
        "amount_gbp": amount if covered else 0,
        "clauses": [pol["clauses"][claim["type"]], pol["clauses"]["excess"]],
        "checks": {
            "R1_cover": f"incident {claim['incident_date']} {'inside' if covered else 'outside'} {pol['start']}..{pol['end']}",
            "R2_amount": f"min({claim['assessed_damage_gbp']}, {pol['vehicle_value_gbp']}) - {pol['excess_gbp']} = {amount}",
            "R4_fraud": (f"fraud signal: reported {days_late} days late, {len(history)} claims on record" if fraud_signal
                         else f"no fraud signal (reported {days_late} days after the incident, {len(history)} claims on record)"),
        },
    }
    if detail == "full":
        result["claim"], result["policy"] = claim, pol
    return result



@tool(permission=ToolPermission.READ_WRITE)
def issue_payout(claim_id: str, amount_gbp: float, context: AgentRun) -> dict:
    """Pay a covered claim. Only for amounts up to 5000 GBP; never for paid claims.

    Args:
        claim_id: Claim reference.
        amount_gbp: Amount from assess_claim.

    Returns:
        The payout record, or an error explaining why it was refused.
    """
    cid = _caller(context)
    if not cid or not _owns(cid, claim_id):   # R5: only the caller's own claims
        return NO_IDENTITY if not cid else {"error": f"No claim {claim_id}."}
    if amount_gbp > APPROVAL_LIMIT_GBP:  # R3 enforced in code, not only in the prompt
        return {"error": f"{amount_gbp} exceeds {APPROVAL_LIMIT_GBP}; route to human approval"}
    if _get(f"/claims/{claim_id}")["status"] == "paid":  # R7
        return {"error": f"{claim_id} is already paid"}
    return requests.post(f"{_backend()}/payouts", timeout=10,
                         headers={"Idempotency-Key": claim_id},  # one payout per claim, ever
                         json={"claim_id": claim_id, "amount_gbp": amount_gbp}).json()


@tool(permission=ToolPermission.READ_WRITE)
def flag_for_review(claim_id: str, reason: str, context: AgentRun) -> dict:
    """Send a claim to a human handler, for fraud signals, declines or approvals.

    Args:
        claim_id: Claim reference.
        reason: One sentence a handler can act on.

    Returns:
        The review record.
    """
    cid = _caller(context)
    if not cid or not _owns(cid, claim_id):
        return NO_IDENTITY if not cid else {"error": f"No claim {claim_id}."}
    if _get(f"/claims/{claim_id}")["status"] == "under_review":   # one review per claim
        return {"status": f"{claim_id} is already with a handler; nothing more to do"}
    return requests.post(f"{_backend()}/reviews", timeout=10,
                         json={"claim_id": claim_id, "reason": reason}).json()
