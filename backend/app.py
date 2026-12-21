"""Northwind Mutual mock claims backend. Run: uvicorn app:app --port 8800"""
import base64, copy, json, secrets, time, uuid
from datetime import date
from urllib.parse import parse_qs
from fastapi import Body, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel

SEED = json.load(open("seed.json"))
app = FastAPI(title="Northwind claims mock")
db: dict = {}

@app.post("/reset")
def reset(body: dict | None = Body(None)):
    """Restore the seed data. signed_in_as: the customer the test user is signed in as
    (see the identity provider below)."""
    db.clear()
    db.update(copy.deepcopy(SEED))
    db["payouts"], db["reviews"] = [], []
    db["signed_in_as"] = (body or {}).get("signed_in_as")
    return {"ok": True}

reset(None)

def _find(kind: str, key: str, value: str):
    for row in db[kind]:
        if row[key] == value:
            return row
    raise HTTPException(404, f"{kind[:-1]} {value} not found")

@app.get("/claims/{claim_id}")
def get_claim(claim_id: str):
    return _find("claims", "claim_id", claim_id)

@app.get("/policies/{policy_id}")
def get_policy(policy_id: str):
    return _find("policies", "policy_id", policy_id)

@app.get("/customers/{customer_id}/claims")
def customer_claims(customer_id: str):
    return [c for c in db["claims"] if c["customer_id"] == customer_id]

class PayoutIn(BaseModel):
    claim_id: str
    amount_gbp: float

@app.post("/payouts")
def create_payout(p: PayoutIn, idempotency_key: str = Header(...)):
    for existing in db["payouts"]:
        if existing["idempotency_key"] == idempotency_key:
            return existing  # replay, not a second payout
    row = {"payout_id": f"PAY-{uuid.uuid4().hex[:6]}", "idempotency_key": idempotency_key,
           **p.model_dump(), "created": date.today().isoformat()}
    db["payouts"].append(row)
    _find("claims", "claim_id", p.claim_id)["status"] = "paid"
    return row

class ReviewIn(BaseModel):
    claim_id: str
    reason: str

@app.post("/reviews")
def create_review(r: ReviewIn):
    row = {"review_id": f"REV-{uuid.uuid4().hex[:6]}", **r.model_dump()}
    db["reviews"].append(row)
    _find("claims", "claim_id", r.claim_id)["status"] = "under_review"
    return row

@app.get("/state")
def state():
    """Read-only snapshot used by the outcome grader in E8."""
    return {"claims": db["claims"], "payouts": db["payouts"], "reviews": db["reviews"]}


# ---- Mock identity provider: stands in for the insurer's IdP (Okta, Entra ID, IBM Verify) ----
# Orchestrate's token-exchange connection (connections/nw_identity.yaml) posts the signed-in
# user's token here as subject_token (RFC 8693) and sends the access token we return to the
# MCP server, which resolves it to a customer with /oauth/introspect (RFC 7662).
# A production IdP verifies the subject token's signature and looks the user up in its
# directory. This mock reads the token's subject unverified and signs every test user in as
# the customer the outcome harness names in /reset (signed_in_as), so each eval case runs
# as its own customer.
ACCESS_TOKENS: dict = {}   # access token -> {"sub", "exp"}
TOKEN_TTL_S = 300


def _subject(token: str) -> str | None:
    try:
        payload = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))["sub"]
    except Exception:
        return None


@app.post("/oauth/token")
async def token_exchange(request: Request):
    form = {k: v[0] for k, v in parse_qs((await request.body()).decode()).items()}
    sub = _subject(form.get("subject_token", ""))
    if form.get("grant_type") != "urn:ietf:params:oauth:grant-type:token-exchange" or not sub:
        raise HTTPException(400, "invalid_grant")
    access = secrets.token_urlsafe(24)
    ACCESS_TOKENS[access] = {"sub": sub, "exp": time.time() + TOKEN_TTL_S}
    return {"access_token": access, "token_type": "Bearer", "expires_in": TOKEN_TTL_S,
            "issued_token_type": "urn:ietf:params:oauth:token-type:access_token"}


@app.post("/oauth/introspect")
async def introspect(request: Request):
    form = {k: v[0] for k, v in parse_qs((await request.body()).decode()).items()}
    t = ACCESS_TOKENS.get(form.get("token", ""))
    if not t or t["exp"] < time.time() or not db.get("signed_in_as"):
        return {"active": False}
    return {"active": True, "sub": t["sub"], "customer_id": db["signed_in_as"]}
