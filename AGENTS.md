# AGENTS.md

Instructions for coding agents (Codex, Claude Code and others) working in this repo.
Humans: start with README.md.

## What this is

A production claims agent for watsonx Orchestrate (Northwind Mutual, motor claims), with
business rules enforced in tool code, an outcome-graded eval suite and a per-case CI gate.

## Commands

| Task | Command |
|---|---|
| Unit tests (rules, guards, eval tooling) | `make unit` |
| Tool contract check against the snapshot | `make contract` |
| Whole pipeline with a simulated agent, no account | `make sim` (`BUG=double_pay` etc. to see the gate fail) |
| Import everything to a tenant | `make import ENV=<env> TOOL_BACKEND=<public backend URL>` |
| Run the regression suite, k trials | `make eval ENV=<env> K=3` |
| Compare the run with the baseline | `make gate` |
| Accept a run as the new baseline (main only) | `make rebaseline` |

Run `make unit contract sim` before every commit; all three need only Python.

## Where things are

- `tools/`: native tools; the money rules live here. `toolkits/claims_mcp/rules.py` is the
  same rules with no ADK imports (MCP server, simulator, LangGraph copy).
- `agents/`, `flows/`, `connections/`, `controls/`: what gets imported to Orchestrate.
- `evals/expected_outcomes.yaml`: the end state every case must reach. `evals/tests/`: the
  conversations. `evals/baselines/`: the committed baseline.
- `backend/`: mock claims system and mock identity provider. `sim/`: simulated agent.
- `evals/comparisons/`: measured comparisons behind design decisions; never imported by
  `make import`. `scripts/`: `approve_payout.py` (supervisor decision), `check_letters.py`.
- `docs/specs/`: one spec per feature. `site-src/`: the guide (`python site-src/build.py`
  writes `docs/index.html`).

## Rules that are never broken

1. Business rules R1 to R7 (README, guide page "The project") are enforced in tool code.
   Never move a money rule (R2, R3, R7) into a prompt, and never weaken a guard to make a
   test pass.
2. Identity comes from the session or token (`AgentRun`, the `nw_identity` connection),
   never from a tool argument or the conversation.
3. Expected outcomes are written from the rules, not from what the agent currently does.
   Never change a case's expected outcome and the behaviour it checks in the same change.
4. The baseline changes only through `make rebaseline` from a green run, in its own commit.
5. A tool signature change needs `make contract-update`, and the snapshot diff is reviewed.
6. Never commit `.env`, API keys or tokens; never commit `evals/results/`.
7. Never import to, or remove from, a tenant unless the task says which tenant.

## Definition of done

- `make unit contract sim` pass.
- Every case the change touches passes k=3 on a tenant, and `make gate` is green.
- A new behaviour has a golden case in `evals/expected_outcomes.yaml` (capability suite
  first; it moves to regression after pass^5 on three nightlies).
- README and the guide match the behaviour; rebuild `docs/index.html` if the guide changed.
  If you moved code the guide quotes, `make unit` fails (`tests/unit/test_guide.py`): fix
  the line range in `site-src/pages/`, re-read the text around it, then
  `python site-src/build.py --accept`.

## Working on a feature

Start from a spec: copy `docs/specs/TEMPLATE.md` to `docs/specs/NNN-<name>.md`, fill in the
rules, golden cases and end states, and agree it before writing code. Plan first, then
implement, then run the eval plan in the spec. `docs/specs/001-supervisor-approval.md` is
a worked example.
