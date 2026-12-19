Created by `make rebaseline` on main after a green nightly; the diff is reviewed like code.

`regression.csv` and `manifest.json` here are a real k=3 run against a watsonx Orchestrate
SaaS tenant (Essentials, eu-gb, groq/openai/gpt-oss-120b, December 2026). Two trial-3 rows
were re-run because the CLI token expired mid-run (now handled by `--env` in the harness).
Your own tenant and model will differ: run `make eval K=3` and `make rebaseline` to replace
them before you rely on `make gate`.
