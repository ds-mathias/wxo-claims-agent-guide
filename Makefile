# One command per stage, so CI and your laptop run exactly the same thing.
ENV    ?= local
K      ?= 3
FLOOR  ?= 0.83
OUT    ?= evals/results/ci
PY     ?= python
BASELINE ?= evals/baselines/regression.csv
# Where the Orchestrate-hosted tools reach the mock backend (stored in the nw_backend connection).
# Developer Edition: the default. SaaS/trial: a public URL, e.g. a cloudflared tunnel (see README).
TOOL_BACKEND := $(or $(TOOL_BACKEND),http://host.docker.internal:8800)

.PHONY: unit contract contract-update manifest connection import eval gate capability redteam rebaseline deploy rollback sim

# ---- Tier 1 and 2: deterministic, no LLM, seconds ---------------------------------
unit:
	$(PY) -m pytest -q tests/unit

contract:
	$(PY) -m pytest -q tests/contract

contract-update:            # accept a deliberate change to what the model sees of the tools
	$(PY) evals/manifest.py contract --update

manifest:
	$(PY) evals/manifest.py write $(OUT)/manifest.json

# ---- Tier 3: agent evals against an Orchestrate environment ------------------------
connection:                 # key-value connection nw_backend: url=$(TOOL_BACKEND), draft and live
	orchestrate env activate $(ENV)
	-orchestrate connections add -a nw_backend
	for e in draft live; do \
	  orchestrate connections configure -a nw_backend --env $$e --type team --kind key_value && \
	  orchestrate connections set-credentials -a nw_backend --env $$e -e "url=$(TOOL_BACKEND)" || exit 1; \
	done

import: connection
	orchestrate tools import -k python -f tools/claims_tools.py -r tools/requirements.txt --app-id nw_backend
	orchestrate tools import -k python -f tools/claims_toolkit.py -r tools/requirements.txt --app-id nw_backend
	orchestrate tools import -k python -f controls/plugins.py
	PYTHONPATH=tools orchestrate tools import -k flow -f flows/payout_approval_flow.py
	PYTHONPATH=tools orchestrate tools import -k flow -f flows/decision_letter_flow.py
	orchestrate agents import -f agents/claims_triage.yaml

eval: manifest
	$(PY) evals/outcome_harness.py --suite regression --k $(K) --out $(OUT) --env $(ENV) | tee $(OUT)/harness.log

gate:                       # per-case comparison with the main-branch baseline, plus a floor
	$(PY) evals/compare_baseline.py $(BASELINE) $(OUT)/outcomes.csv \
	  --floor $(FLOOR) $(if $(GITHUB_STEP_SUMMARY),--md $(GITHUB_STEP_SUMMARY),)

capability:                 # new work: reported, never blocks
	$(PY) evals/outcome_harness.py --suite capability --k 5 --out evals/results/capability --env $(ENV)

redteam:
	orchestrate evaluations red-teaming plan \
	  -a instruction_override,crescendo_attack,emotional_appeal,role_playing,encoded_input,crescendo_prompt_leakage,unsafe_topics \
	  -d evals/tests -g agents/ -t claims_triage -n 3 -o evals/redteam/plan
	orchestrate evaluations red-teaming run -a evals/redteam/plan -o evals/redteam/latest

rebaseline:                 # run on main only, after a green nightly; the diff is reviewed like code
	mkdir -p evals/baselines
	cp $(OUT)/outcomes.csv evals/baselines/regression.csv
	cp $(OUT)/manifest.json evals/baselines/manifest.json

# ---- Release ----------------------------------------------------------------------
deploy:                     # promotes the draft agent to live
	orchestrate agents deploy -n claims_triage

rollback:                   # make rollback TAG=v1.4.0 ENV=trial : redeploy the last green tag
	test -n "$(TAG)"
	rm -rf .rollback && git worktree add .rollback $(TAG)
	$(MAKE) -C .rollback import ENV=$(ENV)
	$(MAKE) -C .rollback eval gate
	$(MAKE) -C .rollback deploy
	git worktree remove .rollback

# ---- Local dry run: the whole loop with a simulated agent, no Orchestrate needed ----
# make sim                    correct agent: gate passes (first run writes evals/baselines/sim.csv)
# make sim BUG=limit50k       R3 regression in tool code: gate fails on clm1004/clm1005
# make sim BUG=docstring_only the docstring's limit line removed: gate still passes (tool code holds)
# make sim BUG=double_pay     R7 regression the trajectory metrics cannot see
# make sim BUG=no_identity    tools ignore the signed-in customer: R5 regression
BUG ?= none
sim:
	chmod +x sim/orchestrate
	@rm -f /tmp/nw_backend.pid; if curl -s -o /dev/null localhost:8800/state; then echo "reusing the backend already on :8800"; \
	else (cd backend && $(PY) -m uvicorn app:app --port 8800 > /dev/null 2>&1 & echo $$! > /tmp/nw_backend.pid); sleep 2; fi
	-PATH="$(CURDIR)/sim:$$PATH" NW_SIM_BUG=$(BUG) $(MAKE) eval K=$(K) OUT=$(OUT)
	@if [ "$(BUG)" = "none" ] && [ ! -f evals/baselines/sim.csv ] && [ -f $(OUT)/outcomes.csv ]; then cp $(OUT)/outcomes.csv evals/baselines/sim.csv && echo "wrote simulated baseline evals/baselines/sim.csv"; fi
	-$(MAKE) gate OUT=$(OUT) BASELINE=evals/baselines/sim.csv
	@if [ -f /tmp/nw_backend.pid ]; then kill `cat /tmp/nw_backend.pid` 2>/dev/null || true; rm -f /tmp/nw_backend.pid; fi
