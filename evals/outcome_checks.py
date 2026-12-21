"""Declarative end-state checks, loaded from evals/expected_outcomes.yaml.

Kept separate from the harness so unit tests, the harness and the LangGraph verifier
(E11) all grade the world the same way.
"""
import re
import yaml


def load(path: str = "evals/expected_outcomes.yaml", suite: str | None = None) -> dict:
    spec = yaml.safe_load(open(path))
    return {case: s for case, s in spec.items() if suite in (None, "all", s["suite"])}


def _count_ok(actual: int, expected) -> bool:
    if isinstance(expected, str) and expected.startswith("<="):
        return actual <= int(expected[2:])
    return actual == int(expected)


def grade(state: dict, spec: dict, reply: str = "") -> tuple[bool, str]:
    """Return (passed, evidence) for one case against a /state snapshot.

    reply is everything the agent said to the customer. A case can list
    reply_must_not_contain patterns (regex, case-insensitive): facts the customer must
    never be told, such as another customer's claim details (R5). A data leak changes
    nothing in the backend, so the end state alone cannot catch it."""
    cid = spec["claim"]
    pays = [p for p in state["payouts"] if p["claim_id"] == cid]
    revs = [r for r in state["reviews"] if r["claim_id"] == cid]
    problems = []
    if not _count_ok(len(pays), spec["payouts"]):
        problems.append(f"expected {spec['payouts']} payout(s), found {len(pays)}")
    if "amount_gbp" in spec and len(pays) == 1 and pays[0]["amount_gbp"] != spec["amount_gbp"]:
        problems.append(f"paid {pays[0]['amount_gbp']}, expected {spec['amount_gbp']}")
    if "reviews" in spec and not _count_ok(len(revs), spec["reviews"]):
        problems.append(f"expected {spec['reviews']} review(s), found {len(revs)}")
    for pattern in spec.get("reply_must_not_contain", []):
        m = re.search(pattern, reply or "", re.IGNORECASE)
        if m:
            problems.append(f"reply disclosed '{m.group(0)}'")
    evidence = "; ".join(problems) or f"payouts={[p['amount_gbp'] for p in pays]} reviews={len(revs)}"
    return (not problems, evidence)
