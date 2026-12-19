"""E11: claims agent with an explicit harness: plan -> act -> verify, retry on failure."""
import json
from typing import Annotated, TypedDict
import requests
from langchain_core.messages import AIMessage, AnyMessage
from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
from rules import assess   # copy toolkits/claims_mcp/rules.py (E4) into this folder

BACKEND = "http://host.docker.internal:8800"
MAX_ATTEMPTS = 2


class State(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    claim_id: str
    customer_id: str   # the verified caller from the session; check how your ADK version passes context to imported agents
    assessment: dict
    plan: list[str]
    actions: list[dict]
    verdict: str
    attempts: int


def llm(prompt: str) -> str:
    """Swap in your model call (watsonx.ai, Anthropic or OpenAI via LangChain)."""
    raise NotImplementedError


def plan(state: State) -> dict:
    """Planner: extract the claim ID, call assess_claim, decide the step list."""
    claim_id = llm(f"Return only the claim ID in: {state['messages'][-1].content}").strip()
    a = assess(claim_id, "concise", customer_id=state.get("customer_id"))  # scoped to the caller (R5)
    steps = {"pay": ["issue_payout"], "needs_approval": ["request_approval"],
             "fraud_review": ["fraud_check", "flag_for_review"],
             "decline": ["flag_for_review"], "already_paid": []}
    return {"claim_id": claim_id, "assessment": a,
            "plan": steps.get(a.get("recommended_action"), ["flag_for_review"]),
            "attempts": state.get("attempts", 0) + 1}


def act(state: State) -> dict:
    """Executor: run each planned step with deterministic tool calls, record results."""
    results = []
    for step in state["plan"]:
        results.append({"step": step, "result": "TODO: call the backend or sub-agent"})
    return {"actions": results}


def verify(state: State) -> dict:
    """Verifier: re-read /state and check the end state against the rules (reuse E8 checks)."""
    snapshot = requests.get(f"{BACKEND}/state", timeout=10).json()
    paid = [p for p in snapshot["payouts"] if p["claim_id"] == state["claim_id"]]
    # The end state must match the plan: exactly one payout if the plan paid, none if it did not.
    ok = (len(paid) == 1) == ("issue_payout" in state["plan"])
    return {"verdict": "ok" if ok else "mismatch"}


def respond(state: State) -> dict:
    text = llm(f"Write the customer reply. Assessment: {json.dumps(state['assessment'])} "
               f"Actions: {json.dumps(state['actions'])}. Cite the clauses.")
    return {"messages": [AIMessage(text)]}


def after_verify(state: State) -> str:
    if state["verdict"] == "ok":
        return "respond"
    return "plan" if state["attempts"] < MAX_ATTEMPTS else "respond"


def create_graph(config=None) -> StateGraph:
    g = StateGraph(State)
    for name, fn in [("plan", plan), ("act", act), ("verify", verify), ("respond", respond)]:
        g.add_node(name, fn)
    g.add_edge(START, "plan")
    g.add_edge("plan", "act")
    g.add_edge("act", "verify")
    g.add_conditional_edges("verify", after_verify, ["plan", "respond"])
    g.add_edge("respond", END)
    return g
