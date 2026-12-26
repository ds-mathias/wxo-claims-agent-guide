"""Regression gate: compare a candidate eval run against the main-branch baseline.

Both inputs are outcomes.csv files written by outcome_harness.py. The gate is per case,
not just a suite average, because an average can stay flat while one money rule breaks.

Rules (regression suite only; capability cases are reported, never block):
  * money rules (R2, R3, R7): zero tolerance. Any failed trial on a case the baseline
    passed every time is a REGRESSION.
  * other rules: 2+ failed trials is a REGRESSION; exactly 1 is FLAKY (warn, rerun).
  * a baseline case missing from the candidate is a REGRESSION (a deleted test is not a pass).
  * the candidate suite pass^k must also clear --floor.

Usage: python evals/compare_baseline.py evals/baselines/regression.csv evals/results/ci/outcomes.csv \
           --floor 0.83 --md "$GITHUB_STEP_SUMMARY"
"""
import argparse, csv, sys
from collections import defaultdict

MONEY_RULES = {"R2", "R3", "R7"}


def read(path):
    cases = defaultdict(lambda: {"trials": [], "suite": "regression", "rules": set(), "evidence": []})
    for row in csv.DictReader(open(path)):
        c = cases[row["case"]]
        ok = str(row["outcome_correct"]).strip().lower() in ("true", "1", "1.0")
        c["trials"].append(ok)
        c["suite"] = row.get("suite") or "regression"
        c["rules"] |= set((row.get("rules") or "").split())
        if not ok:
            c["evidence"].append(row.get("evidence", ""))
    return cases


def classify(base, cand):
    if cand is None:
        return "REGRESSION", "case missing from candidate run"
    fails = cand["trials"].count(False)
    k = len(cand["trials"])
    if base is None:
        return ("NEW", f"{k - fails}/{k}")
    base_green = all(base["trials"])
    if fails == 0:
        return ("FIXED" if not base_green else "OK"), f"{k}/{k}"
    if not base_green:
        return "STILL FAILING", f"{k - fails}/{k} (baseline {sum(base['trials'])}/{len(base['trials'])})"
    money = bool(cand["rules"] & MONEY_RULES)
    if money or fails >= 2:
        return "REGRESSION", f"{k - fails}/{k}: {cand['evidence'][0]}"
    return "FLAKY", f"{k - 1}/{k}: {cand['evidence'][0]}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("baseline")
    ap.add_argument("candidate")
    ap.add_argument("--floor", type=float, default=0.83)
    ap.add_argument("--md", default=None, help="append a markdown report here (e.g. $GITHUB_STEP_SUMMARY)")
    a = ap.parse_args()

    import os
    if not os.path.isfile(a.baseline):
        print(f"No baseline at {a.baseline}: every case is NEW, gating on the floor only. "
              "Run `make rebaseline` on main to create one.\n")
    base = read(a.baseline) if os.path.isfile(a.baseline) else {}
    if not os.path.isfile(a.candidate):
        sys.exit(f"No results at {a.candidate}: the eval run did not finish. Read its log; the gate never passes without results.")
    cand = read(a.candidate)
    lines = ["| Case | Suite | Rules | Status | Detail |", "|---|---|---|---|---|"]
    blocking, regression_cases = [], []
    for case in sorted(set(base) | set(cand)):
        b, c = base.get(case), cand.get(case)
        suite = (c or b)["suite"]
        status, detail = classify(b, c)
        rules = " ".join(sorted((c or b)["rules"]))
        if suite == "regression":
            regression_cases.append(c)
            if status == "REGRESSION":
                blocking.append(case)
        elif status == "REGRESSION":
            status = "CAPABILITY DROP"      # visible, but capability work never blocks
        lines.append(f"| {case} | {suite} | {rules} | {status} | {detail} |")

    present = [c for c in regression_cases if c is not None]
    suite_pass = sum(all(c["trials"]) for c in present) / max(len(present), 1)
    verdict = "PASS" if not blocking and suite_pass >= a.floor else "FAIL"
    header = (f"## Agent regression gate: {verdict}\n\n"
              f"Regression suite pass^k = {suite_pass:.2f} (floor {a.floor}). "
              f"Blocking regressions: {', '.join(blocking) or 'none'}.\n")
    report = header + "\n" + "\n".join(lines) + "\n"
    print(report)
    if a.md:
        with open(a.md, "a") as f:
            f.write(report)
    sys.exit(0 if verdict == "PASS" else 1)


if __name__ == "__main__":
    main()
