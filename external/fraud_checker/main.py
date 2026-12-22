"""E4: fraud_checker as a LangGraph agent imported into Orchestrate. Applies rule R4."""
import re
from datetime import date
import requests
from langchain_core.messages import AIMessage
from langgraph.graph import StateGraph, MessagesState, START, END

LOCAL_BACKEND = "http://host.docker.internal:8800"   # Developer Edition fallback


def _credentials(config) -> dict:
    """Connection values Orchestrate passes to the graph (agent.yaml lists the connections)."""
    return ((config or {}).get("configurable") or {}).get("credentials") or {}


def backend(config) -> str:
    return _credentials(config).get("nw_backend_url", LOCAL_BACKEND).rstrip("/")


def caller(config) -> str | None:
    """The signed-in customer: nw_identity's access token, resolved by the identity provider."""
    token = _credentials(config).get("nw_identity_access_token")
    if not token:
        return None
    info = requests.post(f"{backend(config)}/oauth/introspect", data={"token": token}, timeout=10).json()
    return info.get("customer_id") if info.get("active") else None


def score_risk(state: MessagesState, config=None) -> dict:
    m = re.search(r"CLM-\d{4}", str(state["messages"][-1].content if state["messages"] else ""))
    if not m:
        return {"messages": [AIMessage("I need a claim ID in the form CLM-1234.")]}
    claim_id, base, customer = m.group(0), backend(config), caller(config)
    r = requests.get(f"{base}/claims/{claim_id}", timeout=10)
    if not customer or r.status_code != 200 or r.json()["customer_id"] != customer:   # R5
        return {"messages": [AIMessage(f"No claim {claim_id} for the signed-in customer.")]}
    claim = r.json()
    history = requests.get(f"{base}/customers/{customer}/claims", timeout=10).json()
    days_late = (date.fromisoformat(claim["reported_date"]) - date.fromisoformat(claim["incident_date"])).days
    signals = []
    if days_late > 30:
        signals.append(f"reported {days_late} days after the incident (R4 threshold 30)")
    if len(history) >= 3:
        signals.append(f"{len(history)} claims on record (R4 threshold 3)")
    verdict = "HIGH RISK: refer to the fraud team" if signals else "LOW RISK: no R4 signals"
    detail = "; ".join(signals) or "reported promptly, short claim history"
    return {"messages": [AIMessage(f"{claim_id}: {verdict}. Evidence: {detail}.")]}


def create_graph(config=None) -> StateGraph:
    """Factory named in the agent YAML entrypoint. Returns an uncompiled graph."""
    g = StateGraph(MessagesState)
    g.add_node("score_risk", score_risk)
    g.add_edge(START, "score_risk")
    g.add_edge("score_risk", END)
    return g
