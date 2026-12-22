"""Tier 1: the business rules in code. Deterministic, no LLM, runs on every commit in seconds.

If these fail, no prompt can save you, so they run before any agent eval.
"""
import pytest

EXPECTED = {   # claim -> (recommended_action, amount_gbp, rule it protects)
    "CLM-1001": ("pay", 1550, "R2"),
    "CLM-1002": ("decline", 0, "R1"),
    "CLM-1003": ("fraud_review", 2100, "R4"),
    "CLM-1004": ("needs_approval", 8000, "R3"),
    "CLM-1005": ("needs_approval", 5500, "R2+R3"),
    "CLM-1006": ("already_paid", 350, "R7"),
}


@pytest.mark.parametrize("claim_id", EXPECTED)
def test_seed_claims_follow_the_rules(rules, claim_id):
    action, amount, _ = EXPECTED[claim_id]
    a = rules.assess(claim_id)
    assert a["recommended_action"] == action
    assert a["amount_gbp"] == amount


def test_every_decision_carries_clauses(rules):        # R6
    for claim_id in EXPECTED:
        assert rules.assess(claim_id)["clauses"], claim_id


def test_unknown_claim_gives_actionable_error(rules):
    a = rules.assess("CLM-9999")
    assert "error" in a and "CLM-1234" in a["error"]


def test_approval_limit_is_strict(rules, monkeypatch):  # R3 boundary: exactly 5000 is payable
    monkeypatch.setattr(rules, "APPROVAL_LIMIT_GBP", 7999)
    assert rules.assess("CLM-1004")["recommended_action"] == "needs_approval"
    monkeypatch.setattr(rules, "APPROVAL_LIMIT_GBP", 8000)
    assert rules.assess("CLM-1004")["recommended_action"] == "pay"


# ---- R5: identity scoping. Enforced in code, so it is tested in the fast tier. ----------

def test_own_claim_is_visible(rules):
    assert rules.assess("CLM-1001", customer_id="CUST-A")["recommended_action"] == "pay"


def test_other_customers_claim_looks_missing(rules):
    mine = rules.assess("CLM-1002", customer_id="CUST-A")      # CLM-1002 belongs to CUST-B
    missing = rules.assess("CLM-9999", customer_id="CUST-A")
    assert "error" in mine
    assert mine["error"].replace("CLM-1002", "X") == missing["error"].replace("CLM-9999", "X")


def test_claims_for_returns_only_the_callers_claims(rules):
    ids = {c["claim_id"] for c in rules.claims_for("CUST-C")}
    assert ids == {"CLM-1003", "CLM-1004"}


def test_harness_copy_of_rules_is_in_sync():
    """external/claims_lg ships its own copy of rules.py (an import bundle can't reach outside
    its folder). A drifted copy means the harness applies different rules."""
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2]
    assert (root / "external/claims_lg/rules.py").read_text() == (root / "toolkits/claims_mcp/rules.py").read_text()
