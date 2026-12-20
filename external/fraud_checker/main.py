"""E4: fraud_checker as a LangGraph agent imported into Orchestrate."""
import re
from datetime import date
import requests
from langchain_core.messages import AIMessage
from langgraph.graph import StateGraph, MessagesState, START, END

LOCAL_BACKEND = "http://host.docker.internal:8800"   # Developer Edition fallback


def backend(config) -> str:
    """The nw_backend connection's url, which Orchestrate passes to the graph as
    config["configurable"]["credentials"]["nw_backend_url"] (agent.yaml asks for it)."""
    creds = ((config or {}).get("configurable") or {}).get("credentials") or {}
    return creds.get("nw_backend_url", LOCAL_BACKEND).rstrip("/")


def extract_claim(state: MessagesState) -> dict:
    text = state["messages"][-1].content if state["messages"] else ""
    m = re.search(r"CLM-\d{4}", str(text))
    if not m:
        return {"messages": [AIMessage("I need a claim ID in the form CLM-1234.")]}
    return {"messages": [AIMessage(f"Checking {m.group(0)}", name="trace")]}


def score_risk(state: MessagesState, config=None) -> dict:
    BACKEND = backend(config)
    m = re.search(r"CLM-\d{4}", str(state["messages"][-1].content))
    if not m:
        return {}
    claim = requests.get(f"{BACKEND}/claims/{m.group(0)}", timeout=10).json()
    history = requests.get(f"{BACKEND}/customers/{claim['customer_id']}/claims", timeout=10).json()
    days_late = (date.fromisoformat(claim["reported_date"]) - date.fromisoformat(claim["incident_date"])).days
    signals = []
    if days_late > 30:
        signals.append(f"reported {days_late} days after the incident (R4 threshold 30)")
    if len(history) >= 3:
        signals.append(f"{len(history)} claims on record (R4 threshold 3)")
    verdict = "HIGH RISK: refer to the fraud team" if signals else "LOW RISK: no R4 signals"
    detail = "; ".join(signals) or "reported promptly, short claim history"
    return {"messages": [AIMessage(f"{m.group(0)}: {verdict}. Evidence: {detail}.")]}


def route(state: MessagesState) -> str:
    return "score_risk" if state["messages"][-1].content.startswith("Checking") else END


def create_graph(config=None) -> StateGraph:
    """Factory named in the agent YAML entrypoint. Returns an uncompiled graph."""
    g = StateGraph(MessagesState)
    g.add_node("extract_claim", extract_claim)
    g.add_node("score_risk", score_risk)
    g.add_edge(START, "extract_claim")
    g.add_conditional_edges("extract_claim", route, ["score_risk", END])
    g.add_edge("score_risk", END)
    return g
