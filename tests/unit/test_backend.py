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


def _subject_token(sub: str) -> str:
    import base64, json
    body = base64.urlsafe_b64encode(json.dumps({"sub": sub}).encode()).decode().rstrip("=")
    return f"header.{body}.signature"


def test_token_exchange_resolves_to_signed_in_customer(backend):   # E4 identity
    backend.post("/reset", json={"signed_in_as": "CUST-A"})
    tok = backend.post("/oauth/token", data={"grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
                                             "subject_token": _subject_token("user-1")}).json()["access_token"]
    info = backend.post("/oauth/introspect", data={"token": tok}).json()
    assert info == {"active": True, "sub": "user-1", "customer_id": "CUST-A"}


def test_unknown_token_is_inactive(backend):
    backend.post("/reset", json={"signed_in_as": "CUST-A"})
    assert backend.post("/oauth/introspect", data={"token": "made-up"}).json() == {"active": False}
