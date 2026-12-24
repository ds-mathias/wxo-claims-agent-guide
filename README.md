# Ship agents without regressions

**Read the guide:** https://ds-mathias.github.io/wxo-claims-agent-guide/

This repo is a working example of one question: *how do you add new capability to an AI agent without breaking what it already does?*

The agent is a motor-insurance claims assistant on IBM **watsonx Orchestrate**. A customer asks about their claim, and the agent checks the rules, then pays it, declines it or refers it to a human. Around the agent sits a release pipeline that stops a change from quietly breaking it:

- **Rules live in tool code, not the prompt.** The payout limit is enforced in Python, so a prompt edit can't remove it.
- **Evals grade what happened, not what was said.** Each test resets a mock claims system, runs a conversation, then checks the system: was the right amount paid, once, to the right customer?
- **Every case runs several times (pass^k).** An agent that passes 9 times in 10 still fails real customers.
- **CI compares every case with the last good run.** When you run CI on a pull request, a single new failure on a money rule fails the check, even if the average still looks fine.
- **The customer's identity comes from the signed-in session, never from the chat.** The tools only see that customer's claims.

The guide explains each idea and shows real results from a watsonx Orchestrate SaaS tenant.

## Choose how to run it

| You want to | You need | Time |
|---|---|---|
| [A. See the pipeline work](#a-see-the-pipeline-work-no-orchestrate-account) | Python only | 2 minutes |
| [B. Run it against a real agent](#b-run-it-against-a-real-agent-on-a-saas-tenant) | A watsonx Orchestrate SaaS account (a trial works) | About an hour |
| [C. Run it on your laptop with Developer Edition](#c-developer-edition-optional) | Orchestrate credentials Developer Edition accepts (see C), Docker and about 16 GB of RAM | About an hour |

Use Python 3.11 to 3.13 (the evaluation package used in B and C has no Python 3.14 build yet).

## A. See the pipeline work (no Orchestrate account)

A simulator stands in for the agent, so you can run the test harness, the grader and the CI gate without a model or an API key.

```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
make unit contract           # fast tests: rules, mock system, graders, tool descriptions
make sim                     # correct agent: the gate passes
make sim BUG=limit50k        # payout limit raised in tool code: the gate fails
make sim BUG=no_identity     # tools ignore who is signed in: the gate fails
make sim BUG=double_pay      # pays twice on a retry: only the end-state check notices
```

In the three BUG runs, look for `Agent regression gate: FAIL` and the case it names. The `Error 2 (ignored)` line that follows is expected.

The first `make sim` also saves a simulated baseline (`evals/baselines/sim.csv`) that later runs are compared with. The simulator tests the pipeline, not a model. To test a real model, use B or C.

## B. Run it against a real agent on a SaaS tenant

This is how the results in the guide were produced (Essentials plan, `eu-gb` region, ADK 2.20).

**How it differs from a local setup:** the agent's tools run in IBM's cloud, so they can't reach a server on your laptop. You run the mock claims system locally and give it a temporary public address with a tunnel. The tools read that address from an Orchestrate *connection* called `nw_backend`, which `make import` sets up for you.

**1. Install, and connect the CLI to your tenant.** In Orchestrate, open *Settings → API details* to copy your instance URL and create an API key.

```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt "ibm-watsonx-orchestrate[agentops]"

orchestrate env add -n saas -u "<your instance URL>" -t ibm_iam
orchestrate env activate saas --api-key "<your API key>"
export WO_API_KEY="<your API key>"     # lets long eval runs log in again when the 1-hour token expires
```

**2. Start the mock claims system and a tunnel**, each in its own terminal, then run step 3 from the repo root in a third terminal. On a Mac, install the tunnel with `brew install cloudflared`.

```bash
cd backend && uvicorn app:app --port 8800
cloudflared tunnel --url http://localhost:8800    # prints https://<random>.trycloudflare.com
```

**3. Import the agent, run the evals, run the gate.** Always add `ENV=saas`. Without it, the commands target a local Developer Edition environment.

```bash
make import ENV=saas TOOL_BACKEND=https://<random>.trycloudflare.com
make eval ENV=saas K=1      # one trial per case: a quick check (7 conversations)
make eval ENV=saas K=3      # three trials per case, as the gate expects (21 conversations)
make gate                   # compare each case with the committed baseline
```

The committed baseline in `evals/baselines/` comes from the author's tenant. Your model and tenant will behave a little differently, so once a K=3 run looks right, run `make rebaseline` to make it your baseline, and use `make gate` from then on. `evals/baselines/README.md` explains more.

**4. Optional: the rest of the guide.** Each of these is a page of the guide; run them after step 3.

```bash
make import ENV=saas TOOL_BACKEND=<tunnel> SUPERVISOR=IBMid-XXXXXXXXXX   # supervisor approval (Guardrails page)
make mcp ENV=saas TOOL_BACKEND=<tunnel> MCP_URL=<MCP server tunnel>/mcp  # MCP toolkit with per-user identity (Build page)
make redteam ENV=saas                                                    # generated attacks, graded by end state
```



- The eval harness talks to the mock system directly on `localhost:8800`, to reset it and read the result. Only the agent's tools use the tunnel.
- While the tunnel is running, the mock system is public. Stop the tunnel when you finish.
- The tunnel address changes each time you restart it. Point the tools at the new one with `make connection ENV=saas TOOL_BACKEND=<new address>`.
- Every eval trial is a real conversation and counts against your plan's usage.

**Clean up your tenant afterwards.** This removes only what `make import` created:

```bash
orchestrate agents remove -n claims_triage -k native
orchestrate agents remove -n claims_triage_letters -k native
orchestrate agents remove -n claims_triage_approval -k native    # if you named a SUPERVISOR
for t in get_claim get_policy check_coverage calculate_payout issue_approved_payout list_my_claims \
         assess_claim issue_payout flag_for_review injection_guard customer_id_mask \
         payout_approval_flow decision_letter_flow; do
  orchestrate tools remove -n $t
done
orchestrate connections remove -a nw_backend
# after make mcp:
orchestrate agents remove -n claims_triage_mcp -k native
orchestrate toolkits remove -n claims_db
orchestrate connections remove -a nw_identity
```

## C. Developer Edition (optional)

Developer Edition runs Orchestrate on your laptop in containers. `.env.example` lists the two ways to sign in (an Orchestrate account's API key, or an IBM entitlement key); IBM's [Developer Edition setup guide](https://developer.watson-orchestrate.ibm.com/developer_edition/wxOde_setup) explains which applies to your account.

```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt "ibm-watsonx-orchestrate[agentops]"
cp .env.example .env                   # fill in your credentials
orchestrate server start -e .env -l    # -l also starts Langfuse, which records each agent step
orchestrate env activate local
cd backend && uvicorn app:app --host 0.0.0.0 --port 8800 &
make import eval gate
```

No tunnel is needed. The tools reach your laptop through the default `TOOL_BACKEND` address. As in B, the committed baseline comes from a different tenant: after a K=3 run you're happy with, run `make rebaseline`.

## What's in the repo

| Folder | What it holds |
|---|---|
| `agents/` | The shipped agent, and the same agent with decision letters, with supervisor approval, and with the MCP toolkit |
| `tools/` | The agent's Python tools, which enforce the business rules: cover dates, payout amount, a £5,000 approval limit, fraud checks, own claims only and no double payment |
| `controls/` | Guardrail plugins that check each message before and after the model sees it |
| `backend/` | A fake claims system the agent's tools call. `/reset` restores the starting data before each test; `/state` shows what changed after it, so the grader can check what happened |
| `evals/` | Test cases, the expected end state of each one, the harness, the gate, the baseline, red-team replay, judge calibration, and `comparisons/`: the measured comparisons behind the guide's design decisions (two RAG agents, three context set-ups), not part of the product |
| `tests/` | Unit tests and a snapshot test of what the model sees of each tool. No model needed |
| `sim/` | The simulator used by `make sim` |
| `scripts/` | `approve_payout.py` answers a waiting payout approval as the supervisor, the way a case-management system would; `check_letters.py` runs three claims through the letters agent and prints each letter and the end state |
| `.github/workflows/` | CI for pull requests, nightly runs and releases. They start manually only, because they need a tenant or your own CI machine |
| `flows/` | Supervisor approval of large payouts (imported when you name a supervisor: `make import SUPERVISOR=IBMid-…`), a self-checking decision letter, and `claim_intake_flow.py`, a fixed-step version of claim handling kept to compare with the agent |
| `toolkits/` | An MCP server exposing the same claim rules, scoped to the signed-in customer through a token-exchange connection (`make mcp`) |
| `external/` | Two LangGraph agents that take identity from the same connection: a plan-act-verify version of the claims agent, and a fraud checker |
| `site-src/`, `docs/` | The guide's source and the built site |
| `docs/specs/` | One-page feature specs: `TEMPLATE.md`, and `001-supervisor-approval.md` as a worked example |
| `AGENTS.md`, `CLAUDE.md` | Instructions for coding agents: commands, hard rules, definition of done. `CLAUDE.md` imports `AGENTS.md`, so Codex and Claude Code read the same file |

Each `make` target is one stage of the pipeline, so CI and your laptop run the same commands.

## Start your own project from it

Click **Use this template** on GitHub, delete `evals/comparisons/`, and replace the five domain pieces: the rules, `tools/` with their guards, `backend/`, the eval cases with `evals/expected_outcomes.yaml`, and the agent YAML. The harness, gate, CI, identity, approval and release carry over. The guide's [Make it yours](https://ds-mathias.github.io/wxo-claims-agent-guide/#yours) page gives the build order; start each feature from `docs/specs/TEMPLATE.md`.

(Repo owner: turn on **Settings → General → Template repository** so the button appears.)

## Versions

Tested with ADK 2.20 and evaluation framework 1.6.7 (December 2026). The install commands take the latest versions; pin these if something has changed.

## The site

`docs/` is the GitHub Pages site, built with `python site-src/build.py`. The code shown on the site is read from this repo at build time, and every quoted line range is recorded with a hash: if the code moves, `make unit` fails until the range is fixed and accepted with `python site-src/build.py --accept`.

## Licence

MIT: see [LICENSE](LICENSE). Use it as the starting point for your own project.

Independent learning project. Not affiliated with or endorsed by IBM.
