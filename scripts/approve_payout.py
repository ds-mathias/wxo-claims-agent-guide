"""Answer a waiting payout approval as the supervisor (payout_approval_flow).

The supervisor normally decides in the Orchestrate chat UI, where the approval form
appears as a task assigned to them. A case-management system can answer the same task
through the tenant's flows MCP endpoint, which is what this script does: it lists
payout_approval_flow runs waiting for input, and submits Approve or Reject for each.

Run it with the supervisor's own API key, from the MCP virtual environment
(toolkits/claims_mcp/requirements.txt):

    WO_INSTANCE=... WO_API_KEY=<supervisor's key> .venv-mcp/bin/python scripts/approve_payout.py approve
"""
import asyncio, os, sys
import httpx, requests
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client

FLOW = "payout_approval_flow"


def iam_token(api_key: str) -> str:
    r = requests.post("https://iam.cloud.ibm.com/identity/token", timeout=30, data={
        "grant_type": "urn:ibm:params:oauth:grant-type:apikey", "apikey": api_key})
    r.raise_for_status()
    return r.json()["access_token"]


async def decide(approve: bool) -> None:
    url = os.environ["WO_INSTANCE"].rstrip("/") + "/v1/orchestrate/flows/mcp"
    tasks: list[tuple[str, str]] = []
    found = asyncio.Event()

    async def on_form(ctx, params):           # the approval form, sent to its assignee
        tasks.append((current, params.meta["flow_task_id"]))
        print(f"{current}: form '{params.meta['flow_task_name']}' assigned to {params.meta['assignee']}")
        found.set()
        return types.ElicitResult(action="cancel")   # answered below, by task ID

    headers = {"Authorization": f"Bearer {iam_token(os.environ['WO_API_KEY'])}"}
    async with httpx.AsyncClient(headers=headers, timeout=60) as hc:
        async with streamable_http_client(url, http_client=hc) as (r, w):
            async with ClientSession(r, w, elicitation_callback=on_form) as s:
                await s.initialize()
                runs = (await s.call_tool("list_flows", {"name": FLOW, "state": "input_required"})).structured_content
                for run in runs.get("instances", []):
                    current = run["instance_id"]
                    found.clear()
                    await s.call_tool("subscribe_flow", {"instance_id": current})
                    await s.call_tool("replay_flow_pending_elicitation", {"instance_id": current})
                    await asyncio.wait_for(found.wait(), 60)
                for instance, task in tasks:
                    res = await s.call_tool("submit_flow_elicitation", {
                        "instance_id": instance, "elicitation_id": task,
                        "response": {"action": "accept", "content": {"approved": approve}}})
                    print(instance, "approved" if approve else "rejected", res.structured_content)
                if not tasks:
                    print(f"no {FLOW} runs are waiting for a decision")


if __name__ == "__main__":
    if sys.argv[1:] not in (["approve"], ["reject"]):
        sys.exit("usage: approve_payout.py approve|reject")
    asyncio.run(decide(sys.argv[1] == "approve"))
