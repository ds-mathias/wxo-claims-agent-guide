"""Tier 1: the environment the evals depend on. A broken /reset silently poisons every trial."""


def test_payouts_are_idempotent(backend):               # R7 at the API boundary
    body = {"claim_id": "CLM-1001", "amount_gbp": 1550}
    first = backend.post("/payouts", json=body, headers={"Idempotency-Key": "CLM-1001"}).json()
    again = backend.post("/payouts", json=body, headers={"Idempotency-Key": "CLM-1001"}).json()
    assert first["payout_id"] == again["payout_id"]
    assert len(backend.get("/state").json()["payouts"]) == 1


def test_reset_restores_seed(backend):
    backend.post("/reviews", json={"claim_id": "CLM-1003", "reason": "x"})
    backend.post("/reset")
    s = backend.get("/state").json()
    assert s["payouts"] == [] and s["reviews"] == []
    assert {c["claim_id"]: c["status"] for c in s["claims"]}["CLM-1003"] == "open"
