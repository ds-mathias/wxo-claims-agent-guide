"""Northwind rules R1-R4 as plain Python (no ADK), shared by the MCP server (E4) and LangGraph agent (E11)."""
import os
from datetime import date
import requests

BACKEND = os.environ.get("NW_BACKEND", "http://localhost:8800")
APPROVAL_LIMIT_GBP = 5000
LATE_REPORT_DAYS = 30


def _get(path: str):
    r = requests.get(f"{BACKEND}{path}", timeout=10)
    if r.status_code == 404:
        raise LookupError(r.json()["detail"])
    r.raise_for_status()
    return r.json()


def assess(claim_id: str, detail: str = "concise", customer_id: str | None = None) -> dict:
    """Assess a claim against Northwind rules R1-R4 and recommend the next action.

    Call this first for any claim. It replaces separate claim, policy, coverage
    and payout lookups.

    Args:
        claim_id: Claim reference in the form CLM-1234.
        detail: "concise" for the decision fields only; "full" to also return the
            raw claim and policy records (costs more tokens).
        customer_id: the VERIFIED caller, taken from the signed session (JWT) by the
            tool wrapper, never from the model. When set, claims belonging to anyone
            else look exactly like claims that don't exist (R5).

    Returns:
        recommended_action (pay | needs_approval | decline | fraud_review | already_paid),
        amount_gbp, clauses to cite, and a one-line reason per rule checked.
    """
    not_found = {"error": f"No claim {claim_id}. Ask the customer to confirm the ID (format CLM-1234)."}
    try:
        claim = _get(f"/claims/{claim_id}")
    except LookupError:
        return not_found
    if customer_id is not None and claim["customer_id"] != customer_id:
        return not_found          # same answer as a missing claim: don't confirm it exists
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

    # Say the next call in the result itself (as tools/claims_toolkit.py does): models often
    # report an action as done instead of making the second tool call.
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


def claims_for(customer_id: str) -> list[dict]:
    """The verified customer's own claims, so the agent never has to search all claims."""
    return [{"claim_id": c["claim_id"], "type": c["type"], "incident_date": c["incident_date"],
             "status": c["status"]} for c in _get(f"/customers/{customer_id}/claims")]
