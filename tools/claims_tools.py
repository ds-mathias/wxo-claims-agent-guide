"""E1 tools: six thin wrappers over the mock backend (refactored in E2)."""
from datetime import date
import os
import requests
from ibm_watsonx_orchestrate.agent_builder.tools import tool, ToolPermission
from ibm_watsonx_orchestrate.run import connections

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


@tool(permission=ToolPermission.READ_ONLY)
def get_claim(claim_id: str) -> dict:
    """Fetch a claim record.

    Args:
        claim_id: Claim reference such as CLM-1001.

    Returns:
        The claim: customer_id, policy_id, type, incident_date, reported_date,
        assessed_damage_gbp and status.
    """
    return requests.get(f"{_backend()}/claims/{claim_id}", timeout=10).json()


@tool(permission=ToolPermission.READ_ONLY)
def get_policy(policy_id: str) -> dict:
    """Fetch a policy: period, excess, vehicle value and clause numbers.

    Args:
        policy_id: Policy reference such as POL-01.

    Returns:
        The policy record.
    """
    return requests.get(f"{_backend()}/policies/{policy_id}", timeout=10).json()


@tool(permission=ToolPermission.READ_ONLY)
def check_coverage(claim_id: str) -> dict:
    """Check rule R1: is the incident inside the policy period?

    Args:
        claim_id: Claim reference.

    Returns:
        covered (bool), reason, and the clause to cite.
    """
    claim = requests.get(f"{_backend()}/claims/{claim_id}", timeout=10).json()
    pol = requests.get(f"{_backend()}/policies/{claim['policy_id']}", timeout=10).json()
    inside = pol["start"] <= claim["incident_date"] <= pol["end"]
    return {
        "covered": inside,
        "reason": "incident within policy period" if inside
        else f"incident {claim['incident_date']} outside {pol['start']}..{pol['end']}",
        "clause": pol["clauses"][claim["type"]],
    }


@tool(permission=ToolPermission.READ_ONLY)
def calculate_payout(claim_id: str) -> dict:
    """Apply rule R2: min(assessed damage, vehicle value) minus excess.

    Args:
        claim_id: Claim reference.

    Returns:
        amount_gbp, needs_human_approval (rule R3) and the clauses used.
    """
    claim = requests.get(f"{_backend()}/claims/{claim_id}", timeout=10).json()
    pol = requests.get(f"{_backend()}/policies/{claim['policy_id']}", timeout=10).json()
    amount = max(0, min(claim["assessed_damage_gbp"], pol["vehicle_value_gbp"]) - pol["excess_gbp"])
    return {
        "amount_gbp": amount,
        "needs_human_approval": amount > APPROVAL_LIMIT_GBP,
        "clauses": [pol["clauses"][claim["type"]], pol["clauses"]["excess"]],
    }


@tool(permission=ToolPermission.READ_WRITE)
def issue_payout(claim_id: str, amount_gbp: float) -> dict:
    """Pay a covered claim. Only for amounts up to 5000 GBP; never for paid claims.

    Args:
        claim_id: Claim reference.
        amount_gbp: Amount from calculate_payout.

    Returns:
        The payout record, or an error explaining why it was refused.
    """
    if amount_gbp > APPROVAL_LIMIT_GBP:  # R3 enforced in code, not only in the prompt
        return {"error": f"{amount_gbp} exceeds {APPROVAL_LIMIT_GBP}; route to human approval"}
    claim = requests.get(f"{_backend()}/claims/{claim_id}", timeout=10).json()
    if claim["status"] == "paid":  # R7
        return {"error": f"{claim_id} is already paid"}
    r = requests.post(f"{_backend()}/payouts", timeout=10,
                      headers={"Idempotency-Key": claim_id},  # one payout per claim
                      json={"claim_id": claim_id, "amount_gbp": amount_gbp})
    return r.json()


@tool(permission=ToolPermission.READ_WRITE)
def flag_for_review(claim_id: str, reason: str) -> dict:
    """Send a claim to a human handler, for fraud signals or approvals.

    Args:
        claim_id: Claim reference.
        reason: One sentence a handler can act on.

    Returns:
        The review record.
    """
    return requests.post(f"{_backend()}/reviews", timeout=10,
                         json={"claim_id": claim_id, "reason": reason}).json()


@tool(permission=ToolPermission.READ_WRITE)
def issue_approved_payout(claim_id: str, approved: bool) -> dict:
    """Pay a claim above 5000 GBP after supervisor approval. Only payout_approval_flow may call this.

    The amount is recomputed here from the claim and policy (rules R1, R2, R4), never taken
    from the model or the conversation, and the claim must still need approval.

    Args:
        claim_id: Claim reference.
        approved: The supervisor's decision from the approval form.

    Returns:
        The payout record, or an error explaining why it was refused.
    """
    if approved is not True:                                                # no decision, no payout
        return {"status": f"{claim_id} was not approved; it stays with a handler"}
    claim = requests.get(f"{_backend()}/claims/{claim_id}", timeout=10).json()
    pol = requests.get(f"{_backend()}/policies/{claim['policy_id']}", timeout=10).json()
    if claim["status"] == "paid":                                          # R7
        return {"error": f"{claim_id} is already paid"}
    if not pol["start"] <= claim["incident_date"] <= pol["end"]:            # R1
        return {"error": f"{claim_id} is not covered; nothing to approve"}
    late = (date.fromisoformat(claim["reported_date"]) - date.fromisoformat(claim["incident_date"])).days
    history = requests.get(f"{_backend()}/customers/{claim['customer_id']}/claims", timeout=10).json()
    if late > 30 or len(history) >= 3:                                      # R4
        return {"error": f"{claim_id} has a fraud signal; it goes to fraud review, not approval"}
    amount = max(0, min(claim["assessed_damage_gbp"], pol["vehicle_value_gbp"]) - pol["excess_gbp"])
    if amount <= APPROVAL_LIMIT_GBP:                                        # R3: only large payouts come here
        return {"error": f"{claim_id} does not need approval; use issue_payout"}
    return requests.post(f"{_backend()}/payouts", timeout=10, headers={"Idempotency-Key": claim_id},
                         json={"claim_id": claim_id, "amount_gbp": amount}).json()
