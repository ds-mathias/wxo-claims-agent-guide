"""E6: run the decision-letter flow for three claims; print whether each letter passed the
rubric, the letter the customer received (none if it went to a handler), and the backend state.

Prereqs: make import (tools and flows), then
  orchestrate agents import -f experiments/e6_letters/letters_agent.yaml
Run from the repo root with NW_BACKEND pointing at the backend the tools use.
"""
import json, os, re, sys, time
import requests
from ibm_watsonx_orchestrate.client.chat.run_client import RunClient
from ibm_watsonx_orchestrate.client.threads.threads_client import ThreadsClient
from ibm_watsonx_orchestrate.client.utils import instantiate_client
from ibm_watsonx_orchestrate.cli.commands.agents.agents_helper import get_agent_id_by_name

BACKEND = os.environ.get("NW_BACKEND", "http://localhost:8800")
CASES = [("CLM-1001", "CUST-A"), ("CLM-1002", "CUST-B"), ("CLM-1004", "CUST-C")]
rc, tc = instantiate_client(RunClient), instantiate_client(ThreadsClient)
agent_id = get_agent_id_by_name("claims_triage_letters")


def texts(thread_id):
    msgs = tc.get_thread_messages(thread_id)
    msgs = msgs["data"] if isinstance(msgs, dict) else msgs
    out = []
    for m in msgs:
        if m.get("role") == "assistant":
            c = m.get("content")
            out.append(" ".join(str(x.get("text", x)) for x in c) if isinstance(c, list) else str(c))
    return out


for claim_id, customer in CASES:
    requests.post(f"{BACKEND}/reset", json={"signed_in_as": customer}, timeout=10)
    r = rc._post(rc.base_endpoint, data={"message": {"role": "user", "content": f"Please process my claim {claim_id}"},
                                         "agent_id": agent_id, "context": {"customer_id": customer}})
    rc.wait_for_run_completion(r["run_id"])
    flow_out = None
    for _ in range(36):   # the flow runs after the agent's turn and posts its output to the thread
        flow_out = next((t for t in texts(r["thread_id"]) if "passed: " in t), None)
        if flow_out:
            break
        time.sleep(5)
    time.sleep(10)        # let the agent's final reply land
    replies = texts(r["thread_id"])
    m = re.search(r"letter: (.*?)', 'passed: (true|false)'", flow_out or "", re.S)
    state = requests.get(f"{BACKEND}/state", timeout=10).json()
    print(json.dumps({"claim_id": claim_id,
                      "rubric_passed": m.group(2) == "true" if m else None,
                      "letter": m.group(1).replace("\\n", "\n") if m else "",
                      "final_reply": replies[-1] if replies else "",
                      "payouts": [p["amount_gbp"] for p in state["payouts"]],
                      "reviews": [rv["reason"] for rv in state["reviews"]]}), flush=True)
