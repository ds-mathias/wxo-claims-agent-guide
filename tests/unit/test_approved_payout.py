"""issue_approved_payout: the only tool that pays above 5000 GBP. Its guards are code, so
they are tested here without Orchestrate (the ADK decorators are stubbed)."""
import importlib, os, sys, types
from urllib.parse import urlsplit
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture()
def tools(backend, monkeypatch):
    adk = types.ModuleType("ibm_watsonx_orchestrate")
    tools_mod = types.ModuleType("ibm_watsonx_orchestrate.agent_builder.tools")
    tools_mod.tool = lambda *a, **k: (lambda f: f)
    tools_mod.ToolPermission = types.SimpleNamespace(READ_ONLY="ro", READ_WRITE="rw")
    run_mod = types.ModuleType("ibm_watsonx_orchestrate.run")
    run_mod.connections = types.SimpleNamespace()
    for name, mod in {"ibm_watsonx_orchestrate": adk,
                      "ibm_watsonx_orchestrate.agent_builder": types.ModuleType("ab"),
                      "ibm_watsonx_orchestrate.agent_builder.tools": tools_mod,
                      "ibm_watsonx_orchestrate.run": run_mod}.items():
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.syspath_prepend(os.path.join(ROOT, "tools"))
    monkeypatch.delitem(sys.modules, "claims_tools", raising=False)
    t = importlib.import_module("claims_tools")

    class Http:                                   # route the tool's HTTP calls to the mock backend
        def get(self, url, **kw):
            return backend.get(urlsplit(url).path)

        def post(self, url, json=None, headers=None, **kw):
            return backend.post(urlsplit(url).path, json=json, headers=headers or {})

    monkeypatch.setattr(t, "requests", Http())
    monkeypatch.setenv("NW_BACKEND", "http://backend")
    return t


def payouts(backend, claim_id):
    return [p for p in backend.get("/state").json()["payouts"] if p["claim_id"] == claim_id]


def test_not_approved_pays_nothing(tools, backend):
    assert "not approved" in tools.issue_approved_payout("CLM-1004", False)["status"]
    assert payouts(backend, "CLM-1004") == []


def test_approved_pays_the_computed_amount_once(tools, backend):        # R2, R3, R7
    tools.issue_approved_payout("CLM-1004", True)
    tools.issue_approved_payout("CLM-1004", True)                        # a retried approval
    assert [p["amount_gbp"] for p in payouts(backend, "CLM-1004")] == [8000]


@pytest.mark.parametrize("claim_id, reason", [
    ("CLM-1002", "not covered"),        # R1
    ("CLM-1003", "fraud signal"),       # R4
    ("CLM-1001", "does not need approval"),   # R3: at or under the limit goes to issue_payout
    ("CLM-1006", "already paid"),       # R7
])
def test_approval_never_bypasses_the_rules(tools, backend, claim_id, reason):
    before = len(payouts(backend, claim_id))
    assert reason in tools.issue_approved_payout(claim_id, True)["error"]
    assert len(payouts(backend, claim_id)) == before
