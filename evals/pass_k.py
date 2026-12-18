"""pass@k and pass^k across k independent eval runs.

Reads either result layout:
  - E7: <root>/run*/summary_metrics.csv  (one agentops results dir per run)
  - E8: <root>/outcomes.csv              (written by evals/outcome_harness.py)

Usage: python evals/pass_k.py evals/results/e7 is_success
       python evals/pass_k.py evals/results/e8 outcome_correct
"""
import csv, glob, os, random, sys
from collections import defaultdict

if len(sys.argv) < 2:
    sys.exit(__doc__)
root, metric = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "is_success")


def passed(v) -> bool:
    return str(v).strip().lower() in ("true", "1", "1.0")


trials = defaultdict(list)                       # test case -> [True, False, ...]
outcomes = os.path.join(root, "outcomes.csv")
if os.path.isfile(outcomes):                     # E8 harness layout
    metric = metric if metric != "is_success" else "outcome_correct"
    rows = sorted(csv.DictReader(open(outcomes)), key=lambda r: int(r["trial"]))
    for row in rows:
        trials[row["case"]].append(passed(row.get(metric, "")))
else:                                            # E7 agentops layout
    for path in sorted(glob.glob(f"{root}/run*/summary_metrics.csv")):
        for row in csv.DictReader(open(path)):
            trials[row["dataset_name"]].append(passed(row.get(metric, "")))

if not trials:
    sys.exit(f"No results found in {root}: expected {outcomes} or {root}/run*/summary_metrics.csv")

k = min(len(v) for v in trials.values())
print(f"{len(trials)} cases x {k} trials, metric={metric}\n")
for case, r in sorted(trials.items()):
    r = r[:k]
    print(f"{case:32} p={sum(r)/k:.2f}  pass@{k}={'Y' if any(r) else 'N'}  pass^{k}={'Y' if all(r) else 'N'}")

def suite(rows):  # share of cases that passed every trial
    return sum(all(r[:k]) for r in rows) / len(rows)

cases = list(trials.values())
boot = sorted(suite(random.choices(cases, k=len(cases))) for _ in range(2000))
p1 = sum(sum(r[:k]) for r in cases) / (k * len(cases))
print(f"\nmean per-trial success {p1:.2f} | pass@{k} {sum(any(r[:k]) for r in cases)/len(cases):.2f} "
      f"| pass^{k} {suite(cases):.2f} (95% CI {boot[50]:.2f}-{boot[1949]:.2f})")