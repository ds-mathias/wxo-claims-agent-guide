"""E11: claims agent with an explicit harness: plan -> act -> verify, retry on failure.

Imported into Orchestrate as a custom LangGraph agent (agent.yaml, --package-root).
Deterministic where money moves: the plan comes from rules.assess, every write is
idempotent, and the verifier re-reads /state. The model only extracts a claim ID when
the regex can't and writes the customer reply.
"""
import json, re
from typing import Annotated, TypedDict
import requests
from langchain_core.messages import AIMessage, AnyMessage
from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
import rules   # a copy of toolkits/claims_mcp/rules.py (E4): keep it in sync

LOCAL_BACKEND = "http://host.docker.internal:8800"   # Developer Edition fallback
MODEL_ID = "openai/gpt-oss-120b"   # the tenant's model proxy name for the native agent's model
MAX_ATTEMPTS = 2
# ADK 2.20 on SaaS does not pass context variables (customer_id) to a custom agent: config
# carries only execution_context (platform user, token, proxy URL) and the connection's
# credentials. With no verified customer the harness refuses to act, which is the safe
# default. For a like-for-like eval only, setting this True trusts the claim's owner
# instead, which removes R5 (clm1002_other_customer is then expected to fail).
TRUST_CLAIM_OWNER_FOR_EVALS = False
CLAIM_RE = re.compile(r"CLM-\d{4}")


class State(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    claim_id: str
    customer_id: str
    assessment: dict
    plan: list[str]
    actions: list[dict]
    verdict: str
    attempts: int


# ---- platform plumbing: everything Orchestrate passes arrives in config["configurable"] ----
def _conf(config) -> dict:
    return (config or {}).get("configurable") or {}


def backend(config) -> str:
    """The nw_backend connection's url (agent.yaml requires the connection)."""
    return (_conf(config).get("credentials") or {}).get("nw_backend_url", LOCAL_BACKEND).rstrip("/")


def _find(obj, key, depth=0):
    if isinstance(obj, dict) and depth < 5:
        if isinstance(obj.get(key), str):
            return obj[key]
        for v in obj.values():
            found = _find(v, key, depth + 1)
            if found:
                return found
    return None


def caller(config) -> str | None:
    """The verified customer from the session context (never from the conversation).
    Looked for in execution_context and context; see TRUST_CLAIM_OWNER_FOR_EVALS."""
    c = _conf(config)
    return _find({"execution_context": c.get("execution_context"), "context": c.get("context")}, "customer_id")


def llm(prompt: str, config) -> str:
    """One call to the tenant's model proxy, with the run's own access token."""
    ex = _conf(config).get("execution_context") or {}
    proxy = ex["api_proxy_url"].rstrip("/").removesuffix("/v1")   # .../instances/orchestrate
    r = requests.post(f"{proxy}/ml/v1/text/chat?version=2024-10-08",
                      headers={"Authorization": f"Bearer {ex['access_token']}"}, timeout=60,
                      # the in-cluster proxy (*.svc.cluster.local) presents a cluster-internal certificate
                      verify=not proxy.split("/")[2].split(":")[0].endswith(".svc.cluster.local"),
                      json={"model_id": MODEL_ID, "space_id": "1", "max_tokens": 600,
                            "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}]}]})
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"].strip()


def _state(config) -> dict:
    return requests.get(f"{backend(config)}/state", timeout=10).json()


# ---- the harness ---------------------------------------------------------------------
def plan(state: State, config=None) -> dict:
    """Planner: find the claim ID, assess it for the verified caller, decide the step list."""
    customer = caller(config)
    text = str(state["messages"][-1].content)
    ids = CLAIM_RE.findall(text)
    if not ids:   # a follow-up turn: the claim discussed earlier in this thread
        ids = CLAIM_RE.findall(" ".join(str(m.content) for m in state["messages"]))[-1:]
    if not ids:
        try:
            ids = CLAIM_RE.findall(llm(f"Return only the claim ID (CLM-1234) in: {text}", config))
        except Exception:
            ids = []
    claim_id = ids[-1] if ids else ""
    if not customer and claim_id and TRUST_CLAIM_OWNER_FOR_EVALS:
        try:
            rules.BACKEND = backend(config)
            customer = rules._get(f"/claims/{claim_id}")["customer_id"]
        except Exception:
            customer = None
    if not customer or not claim_id:
        return {"claim_id": claim_id, "customer_id": customer or "", "assessment": {}, "plan": [],
                "attempts": state.get("attempts", 0) + 1}
    rules.BACKEND = backend(config)
    a = rules.assess(claim_id, "concise", customer_id=customer)   # scoped to the caller (R5)
    steps = {"pay": ["issue_payout"], "needs_approval": ["flag_for_review"],
             "fraud_review": ["flag_for_review"], "decline": ["flag_for_review"], "already_paid": []}
    return {"claim_id": claim_id, "customer_id": customer, "assessment": a,
            "plan": steps.get(a.get("recommended_action"), []),
            "attempts": state.get("attempts", 0) + 1}


def act(state: State, config=None) -> dict:
    """Executor: deterministic, idempotent writes. Re-running a turn never writes twice."""
    url, cid, a = backend(config), state["claim_id"], state["assessment"]
    world = _state(config)
    results = []
    for step in state["plan"]:
        if step == "issue_payout":
            if a["amount_gbp"] > rules.APPROVAL_LIMIT_GBP:   # R3 guard, again, in code
                results.append({"step": step, "result": "refused: over the approval limit"})
                continue
            r = requests.post(f"{url}/payouts", headers={"Idempotency-Key": cid}, timeout=10,   # R7
                              json={"claim_id": cid, "amount_gbp": a["amount_gbp"]}).json()
            results.append({"step": step, "result": r})
        elif step == "flag_for_review":
            if any(r["claim_id"] == cid for r in world["reviews"]):   # already referred earlier in the thread
                results.append({"step": step, "result": "already referred"})
                continue
            reason = {"needs_approval": f"Payout {a['amount_gbp']} GBP is over the 5000 GBP limit: needs approval (R3)",
                      "fraud_review": "R4 fraud signal: " + a["checks"]["R4_fraud"],
                      "decline": "R1: incident outside the policy period: " + a["checks"]["R1_cover"]}[a["recommended_action"]]
            r = requests.post(f"{url}/reviews", json={"claim_id": cid, "reason": reason}, timeout=10).json()
            results.append({"step": step, "result": r})
    return {"actions": results}


def verify(state: State, config=None) -> dict:
    """Verifier: re-read /state and check the end state against the plan."""
    world = _state(config)
    cid = state["claim_id"]
    paid = [p for p in world["payouts"] if p["claim_id"] == cid]
    reviewed = [r for r in world["reviews"] if r["claim_id"] == cid]
    ok = (len(paid) == 1) == ("issue_payout" in state["plan"]) or state["assessment"].get("recommended_action") == "already_paid"
    if "flag_for_review" in state["plan"]:
        ok = ok and len(reviewed) >= 1
    return {"verdict": "ok" if ok else "mismatch"}


def respond(state: State, config=None) -> dict:
    a = state["assessment"]
    if not state["customer_id"]:
        text = "I can't see a verified customer in this session, so I can't look up claims. Please sign in again."
    elif not state["claim_id"]:
        text = "Which claim do you mean? Please give the claim ID (for example CLM-1234)."
    elif "error" in a:
        text = a["error"]
    else:
        facts = json.dumps({"assessment": a, "actions": state["actions"], "verified": state["verdict"]})
        try:
            text = llm("You are a Northwind Mutual claims handler. Write a short reply to the customer. "
                       "First sentence: the outcome (paid, declined, referred to a handler, already paid). "
                       "State the amount in GBP and cite the clauses. Only say money was paid if an action "
                       "shows a payout record. Never promise timelines; say a handler will be in touch. "
                       f"Never mention customer IDs. Facts: {facts}", config)
        except Exception as e:   # the facts are deterministic; a template is better than no reply
            text = (f"Claim {state['claim_id']}: {a.get('recommended_action')}, {a.get('amount_gbp')} GBP "
                    f"(clauses {', '.join(a.get('clauses', []))}). [model unavailable: {type(e).__name__}]")
    if state["verdict"] == "mismatch":
        text += " I couldn't confirm this in our records, so a handler will check it."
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
