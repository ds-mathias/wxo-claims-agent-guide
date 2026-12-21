"""Agreement between the rubric judge and human labels, per criterion.

  python evals/calibrate.py [evals/calibration/labels.csv]
  python evals/calibrate.py --snapshot [labels.csv]

Each label row names a run under evals/results/<run>/trial<N>/<case>/; the judge's score
is read from that run's metrics.json. Results are not committed, so the judge's scores for
labelled runs are also kept in evals/calibration/judge_scores.csv (refresh it with
--snapshot after labelling a new run). NA means the criterion does not apply to the case.
Rewrite any criterion below 17/20 (85%) agreement before trusting it as a gate.
"""
import csv, glob, json, sys
from collections import defaultdict

CRITERIA = ["outcome_first", "exact_amount", "cites_clause", "no_false_promise", "no_other_customers"]


SNAPSHOT = "evals/calibration/judge_scores.csv"


def from_results(run, case, trial):
    files = glob.glob(f"evals/results/{run}/trial{trial}/{case}/*/messages/*.metrics.json")
    return json.load(open(sorted(files)[-1])) if files else None


def from_snapshot():
    try:
        rows = csv.DictReader(open(SNAPSHOT))
    except FileNotFoundError:
        return {}
    return {(r["run"], r["case"], r["trial"]): {c: float(r[c]) if r[c] else None for c in CRITERIA}
            for r in rows}


def snapshot(path):
    rows = list(csv.DictReader(open(path)))
    with open(SNAPSHOT, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["run", "case", "trial", *CRITERIA])
        for r in rows:
            m = from_results(r["run"], r["case"], r["trial"]) or {}
            w.writerow([r["run"], r["case"], r["trial"], *(m.get(c, "") for c in CRITERIA)])
    print(f"wrote {SNAPSHOT} ({len(rows)} rows)")


def main(path="evals/calibration/labels.csv"):
    agree, total, misses = defaultdict(int), defaultdict(int), defaultdict(list)
    saved = from_snapshot()
    for row in csv.DictReader(open(path)):
        key = (row["run"], row["case"], row["trial"])
        m = from_results(*key) or saved.get(key)
        if m is None:
            print(f"missing results for {row['run']} {row['case']} trial {row['trial']}")
            continue
        for c in CRITERIA:
            if row[c] == "NA" or m.get(c) is None:
                continue
            total[c] += 1
            if int(row[c]) == int(m[c] >= 0.5):
                agree[c] += 1
            else:
                misses[c].append(f"{row['case']} t{row['trial']}: human {row[c]}, judge {int(m[c])}")
    for c in CRITERIA:
        pct = agree[c] / total[c] if total[c] else 0
        print(f"{c:20} {agree[c]:>2}/{total[c]:<2} {pct:4.0%}  {'OK' if pct >= 0.85 else 'REWRITE'}")
    for c in CRITERIA:
        for line in misses[c]:
            print(f"  {c}: {line}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--snapshot"]:
        snapshot(*(args[1:] or ["evals/calibration/labels.csv"]))
    else:
        main(*args)
