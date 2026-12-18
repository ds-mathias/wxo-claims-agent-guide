"""Northwind Mutual mock claims backend. Run: uvicorn app:app --port 8800"""
import copy, json, uuid
from datetime import date
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

SEED = json.load(open("seed.json"))
app = FastAPI(title="Northwind claims mock")
db: dict = {}

@app.post("/reset")
def reset():
    db.clear()
    db.update(copy.deepcopy(SEED))
    db["payouts"], db["reviews"] = [], []
    return {"ok": True}

reset()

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
