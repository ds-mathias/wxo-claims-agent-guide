Created by `make rebaseline` on main after a green nightly; the diff is reviewed like code.

`regression.csv` and `manifest.json` here are a real k=3 run against a watsonx Orchestrate
SaaS tenant (Essentials, eu-gb, groq/openai/gpt-oss-120b, December 2026). Two trial-3 rows
were re-run because the CLI token expired mid-run (now handled by `--env` in the harness).
Your own tenant and model will differ: run `make eval K=3` and `make rebaseline` to replace
them before you rely on `make gate`.

Two later changes (the R4 check now says "no fraud signal" when clean, and the agent is told
not to promise timelines) were re-checked only on clm1001_pay and clm1002_decline at k=3
(3/3 each, and CLM-1002 no longer mentions fraud). The rest of this baseline predates them:
run the full suite and `make rebaseline` before trusting the gate on your own tenant.
