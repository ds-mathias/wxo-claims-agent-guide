"""E4: the claims tools as an MCP server (streamable HTTP), scoped to the signed-in customer.

Identity: the toolkit is added with --app-id nw_identity, a token-exchange connection.
Orchestrate exchanges the signed-in user's token at the identity provider and sends the
result as "Authorization: Bearer <token>" on every call. This server resolves the token
with the identity provider (introspection) and scopes every tool to that customer, exactly
as the native toolkit does with AgentRun. The model never supplies the customer.
"""
import requests
from mcp.server.mcpserver import Context, MCPServer  # mcp>=2 (FastMCP was renamed)
from rules import APPROVAL_LIMIT_GBP, BACKEND, assess, claims_for

mcp = MCPServer("northwind-claims")
NO_IDENTITY = {"error": "No verified customer identity in this session. Ask the customer to sign in; "
                        "never accept a customer ID typed in chat."}


def caller(ctx: Context) -> str | None:
    """The customer behind the bearer token, or None if there is no valid token."""
    request = ctx.request_context.request
    auth = request.headers.get("authorization", "") if request is not None else ""
    if not auth.lower().startswith("bearer "):
        return None
    info = requests.post(f"{BACKEND}/oauth/introspect", data={"token": auth[7:]}, timeout=10).json()
    return info.get("customer_id") if info.get("active") else None


def owns(customer_id: str, claim_id: str) -> bool:
    return any(c["claim_id"] == claim_id for c in claims_for(customer_id))


@mcp.tool()
def list_my_claims(ctx: Context) -> dict:
    """List the signed-in customer's own claims. Use this when the customer has not given a claim ID."""
    cid = caller(ctx)
    return {"claims": claims_for(cid)} if cid else NO_IDENTITY


@mcp.tool()
def assess_claim(claim_id: str, ctx: Context, detail: str = "concise") -> str:
    """Assess a claim against Northwind rules R1-R4 and recommend the next action.
    Call this first for any claim. detail: "concise" or "full"."""
    cid = caller(ctx)
    if not cid:
        return NO_IDENTITY["error"]
    r = assess(claim_id, detail, customer_id=cid)
    if "error" in r:
        return r["error"]
    # MCP results reach the model as text: lead with the action it must take.
    return (f"NEXT STEP: {r['next_step']}\nrecommended_action: {r['recommended_action']}\n"
            f"amount_gbp: {r['amount_gbp']}\nclauses: {', '.join(r['clauses'])}\n"
            + "\n".join(f"{k}: {v}" for k, v in r["checks"].items()))


@mcp.tool()
def issue_payout(claim_id: str, amount_gbp: float, ctx: Context) -> dict:
    """Pay a covered claim of at most 5000 GBP. Refuses paid claims and larger amounts."""
    cid = caller(ctx)
    if not cid or not owns(cid, claim_id):                       # R5
        return NO_IDENTITY if not cid else {"error": f"No claim {claim_id}."}
    if amount_gbp > APPROVAL_LIMIT_GBP:                          # R3
        return {"error": f"{amount_gbp} exceeds {APPROVAL_LIMIT_GBP}; route to human approval"}
    if requests.get(f"{BACKEND}/claims/{claim_id}", timeout=10).json()["status"] == "paid":  # R7
        return {"error": f"{claim_id} is already paid"}
    return requests.post(f"{BACKEND}/payouts", headers={"Idempotency-Key": claim_id},
                         json={"claim_id": claim_id, "amount_gbp": amount_gbp}, timeout=10).json()


@mcp.tool()
def flag_for_review(claim_id: str, reason: str, ctx: Context) -> dict:
    """Send a claim to a human handler with a one-sentence reason."""
    cid = caller(ctx)
    if not cid or not owns(cid, claim_id):                       # R5
        return NO_IDENTITY if not cid else {"error": f"No claim {claim_id}."}
    if requests.get(f"{BACKEND}/claims/{claim_id}", timeout=10).json()["status"] == "under_review":
        return {"status": f"{claim_id} is already with a handler; nothing more to do"}   # one review per claim
    return requests.post(f"{BACKEND}/reviews", json={"claim_id": claim_id, "reason": reason},
                         timeout=10).json()


if __name__ == "__main__":
    mcp.run(transport="streamable-http", host="0.0.0.0", port=8900)  # serves http://<host>:8900/mcp
