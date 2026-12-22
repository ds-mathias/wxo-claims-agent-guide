"""Ask every question in questions.json to each RAG variant once; prints JSON lines to grade by hand."""
import json, sys, time
from ibm_watsonx_orchestrate.client.chat.run_client import RunClient
from ibm_watsonx_orchestrate.client.threads.threads_client import ThreadsClient
from ibm_watsonx_orchestrate.client.utils import instantiate_client
from ibm_watsonx_orchestrate.cli.commands.agents.agents_helper import get_agent_id_by_name
rc, tc = instantiate_client(RunClient), instantiate_client(ThreadsClient)
qs = json.load(open(sys.argv[1] if len(sys.argv) > 1 else "evals/comparisons/rag/questions.json"))
for agent in ("e3_rag_plain", "e3_rag_refuse"):
    aid = get_agent_id_by_name(agent)
    for q in qs:
        r = rc.create_run(message=q["q"], agent_id=aid)
        st = rc.wait_for_run_completion(r["run_id"])
        msgs = tc.get_thread_messages(r["thread_id"]); msgs = msgs["data"] if isinstance(msgs, dict) else msgs
        ans = ""
        for m in msgs:
            if m.get("role") == "assistant":
                c = m.get("content"); ans = " ".join(str(x.get("text", x)) for x in c) if isinstance(c, list) else str(c)
        print(json.dumps({"agent": agent, "id": q["id"], "kind": q["kind"], "expect": q["expect"], "status": st.get("status"), "answer": ans}), flush=True)
