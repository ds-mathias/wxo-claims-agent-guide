import time, json, sys
from ibm_watsonx_orchestrate.client.chat.run_client import RunClient
from ibm_watsonx_orchestrate.client.threads.threads_client import ThreadsClient
from ibm_watsonx_orchestrate.client.utils import instantiate_client
from ibm_watsonx_orchestrate.cli.commands.agents.agents_helper import get_agent_id_by_name
rc, tc = instantiate_client(RunClient), instantiate_client(ThreadsClient)
Q = "For claim CLM-1001, do the adjuster notes say anything about what the car was being used for at the time of the accident?"
k = int(sys.argv[1]) if len(sys.argv) > 1 else 3
for v in "abc":
    aid = get_agent_id_by_name(f"e5_notes_{v}")
    for t in range(k):
        t0 = time.time()
        r = rc.create_run(message=Q, agent_id=aid)
        st = rc.wait_for_run_completion(r["run_id"])
        dt = time.time() - t0
        msgs = tc.get_thread_messages(r["thread_id"]); msgs = msgs["data"] if isinstance(msgs, dict) else msgs
        ans = ""
        for m in msgs:
            if m.get("role") == "assistant":
                c = m.get("content"); ans = " ".join(str(x.get("text", x)) for x in c) if isinstance(c, list) else str(c)
        usage = {k2: st.get(k2) for k2 in st if "usage" in k2 or "token" in k2}
        ok = "312" in ans and ("deliver" in ans.lower() or "business" in ans.lower())
        print(json.dumps({"variant": v, "trial": t + 1, "status": st.get("status"), "found_312": ok, "secs": round(dt, 1), "usage": usage, "answer": ans[:300]}), flush=True)
