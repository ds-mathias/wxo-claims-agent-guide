# E5: context engineering

Three agents ask the same question ("what was the car being used for?") about 600 adjuster
notes where only note 312 matters. Each variant gets its own agent so nothing else changes.

```bash
orchestrate tools import -k python -f exercises/e5/adjuster_notes.py
for v in a b c; do orchestrate agents import -f exercises/e5/notes_agent_$v.yaml; done
python exercises/e5/run_e5.py 3      # trials per variant; prints JSON lines
```

| Variant | Found note 312 | Total tokens per run | Notes |
|---|---|---|---|
| a. no handling (all 600 notes) | 3/3 | 10.6k to 12.9k | |
| b. compaction_settings (large message summarised) | 0/3 | 1.4k to 2.4k | the summary kept only the filler, and the agent said the notes didn't mention it |
| c. find_adjuster_notes(query, limit) | 3/3 | 0.78k to 0.80k | |

Real run, SaaS tenant (Essentials, eu-gb, groq/openai/gpt-oss-120b), 20 Dec 2026, k=3.
