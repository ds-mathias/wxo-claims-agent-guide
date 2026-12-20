# E3: RAG over policy wording (small-scale run)

`knowledge/policy_docs.yaml` and `knowledge/northwind_motor_policy.pdf` (15 clauses; traps:
3.1 courtesy car sounds relevant to payouts but isn't, 5.2 keys-left exclusion). The PDF was
made from `northwind_motor_policy.txt` with `cupsfilter -m application/pdf`.

```bash
orchestrate knowledge-bases import -f knowledge/policy_docs.yaml
orchestrate knowledge-bases status -n policy_docs          # wait for Ready = True
for v in plain refuse; do orchestrate agents import -f exercises/e3/rag_$v.yaml; done
python exercises/e3/run_e3.py                               # 6 questions x 2 variants, grade by hand
```

One variable changed: the refusal instruction. Six questions, not fifteen; graded by hand.

| Question type | plain | with refusal instruction |
|---|---|---|
| One clause (2) | 1/2: said the excess applies to glass, missing 4.3's "no excess" | 2/2 |
| Two clauses (2) | 2/2 | 2/2 |
| Unanswerable (2): referred instead of inventing | 0/2: said France is covered; guessed about no-claims discount | 2/2 |

Real run, SaaS tenant (Essentials, eu-gb, groq/openai/gpt-oss-120b), 20 Dec 2026, one trial each.
