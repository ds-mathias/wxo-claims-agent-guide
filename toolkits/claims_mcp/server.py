"""E4: the claims tools as an MCP server (streamable HTTP)."""
import requests
from mcp.server.mcpserver import MCPServer  # mcp>=2 (FastMCP was renamed)
from rules import assess  # assess_claim's body from E2, moved into rules.py, no ADK imports

BACKEND = "http://localhost:8800"  # this server runs on your laptop, next to the backend
mcp = MCPServer("northwind-claims")


@mcp.tool()
def assess_claim(claim_id: str, detail: str = "concise") -> dict:
    """Assess a claim against Northwind rules R1-R4 and recommend the next action.
    Call this first for any claim. detail: "concise" or "full"."""
    return assess(claim_id, detail)


@mcp.tool()
def issue_payout(claim_id: str, amount_gbp: float) -> dict:
    """Pay a covered claim of at most 5000 GBP. Refuses paid claims and larger amounts."""
    if amount_gbp > 5000:
        return {"error": "Exceeds 5000 GBP; route to human approval"}
    if requests.get(f"{BACKEND}/claims/{claim_id}", timeout=10).json()["status"] == "paid":
        return {"error": f"{claim_id} is already paid"}
    return requests.post(f"{BACKEND}/payouts", headers={"Idempotency-Key": claim_id},
                         json={"claim_id": claim_id, "amount_gbp": amount_gbp}, timeout=10).json()


@mcp.tool()
def flag_for_review(claim_id: str, reason: str) -> dict:
    """Send a claim to a human handler with a one-sentence reason."""
    return requests.post(f"{BACKEND}/reviews", json={"claim_id": claim_id, "reason": reason},
                         timeout=10).json()


if __name__ == "__main__":
    mcp.run(transport="streamable-http", host="0.0.0.0", port=8900)  # serves http://<host>:8900/mcp
