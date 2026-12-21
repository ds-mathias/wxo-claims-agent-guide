"""E8, productionised: outcome-graded pass^k harness around `orchestrate evaluations evaluate`.

For every trial and every case: reset the backend, run that one test, snapshot the
backend state, and grade the END STATE (evals/expected_outcomes.yaml), not the tool path.

Usage: python evals/outcome_harness.py --k 5 --suite regression --out evals/results/ci
"""
import argparse, csv, glob, os, subprocess, sys
from collections import defaultdict
import requests

sys.path.insert(0, os.path.dirname(__file__))
from outcome_checks import load, grade

BACKEND = os.environ.get("NW_BACKEND", "http://localhost:8800")   # the harness runs next to the backend
TEST_DIRS = {"regression": "evals/tests", "capability": "evals/capability"}


def journey_success(run_dir: str):
    for path in glob.glob(f"{run_dir}/**/summary_metrics.csv", recursive=True):
        for row in csv.DictReader(open(path)):
            return str(row.get("is_success", "")).lower() in ("true", "1", "1.0")
    return None   # the run crashed: count as a failure and read the logs


def agent_reply(run_dir: str) -> str:
    """Everything the agent said to the customer in this run (text messages only)."""
    import json
    texts = []
    for path in glob.glob(f"{run_dir}/**/messages/*.messages.json", recursive=True):
        for m in json.load(open(path)):
            if m.get("role") == "assistant" and m.get("type") == "text":
                texts.append(str(m.get("content", "")))
    return "\n".join(texts)


def refresh_login(env: str | None):
    """SaaS tokens last an hour and `evaluations evaluate` asks for the API key on a
    terminal when one expires, which fails mid-run. Re-activate with WO_API_KEY first."""
    key = os.environ.get("WO_API_KEY")
    if env and env != "local" and key:
        subprocess.run(["orchestrate", "env", "activate", env, "--api-key", key],
                       check=False, stdout=subprocess.DEVNULL)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--suite", default="regression", choices=["regression", "capability", "all"])
    ap.add_argument("--out", default="evals/results/e8")
    ap.add_argument("--config", default="evals/config.yaml")
    ap.add_argument("--env", default=None, help="Orchestrate env to re-activate each trial (needs WO_API_KEY)")
    a = ap.parse_args()

    cases = load(suite=a.suite)
    rows = []
    for trial in range(1, a.k + 1):
        refresh_login(a.env)
        for case, spec in cases.items():
            test_file = f"{TEST_DIRS[spec['suite']]}/{case}.json"
            base = {"case": case, "suite": spec["suite"], "rules": " ".join(spec.get("rules", [])),
                    "trial": trial}
            if not os.path.isfile(test_file):
                # Never let a missing test pass vacuously.
                print(f"ERROR: {test_file} not found; counting {case} as FAIL")
                rows.append({**base, "outcome_correct": False, "journey_success": None,
                             "evidence": f"missing test file {test_file}"})
                continue
            requests.post(f"{BACKEND}/reset", timeout=10)
            run_dir = f"{a.out}/trial{trial}/{case}"
            subprocess.run(["orchestrate", "evaluations", "evaluate", "-c", a.config,
                            "-p", test_file, "-o", run_dir], check=False)
            journey = journey_success(run_dir)
            if journey is None:
                # No results: the run crashed. An untouched backend would otherwise pass
                # every "nothing should happen" check.
                ok, reason = False, "run failed: no results"
            else:
                ok, reason = grade(requests.get(f"{BACKEND}/state", timeout=10).json(), spec, agent_reply(run_dir))
            rows.append({**base, "outcome_correct": ok, "journey_success": journey, "evidence": reason})
            print(f"trial {trial} {case:24} outcome={'PASS' if ok else 'FAIL'}  {reason}", flush=True)

    os.makedirs(a.out, exist_ok=True)
    with open(f"{a.out}/outcomes.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)

    by_case = defaultdict(list)
    for r in rows:
        by_case[r["case"]].append(r["outcome_correct"])
    print(f"\npass^{a.k} by case:")
    for case, r in by_case.items():
        print(f"  {case:24} {sum(r)}/{len(r)}  pass^{a.k}={'Y' if all(r) else 'N'}")
    suite = sum(all(r) for r in by_case.values()) / len(by_case)
    print(f"suite pass^{a.k} = {suite:.2f}")

    # Where path-based and outcome-based grading disagree: the interesting bugs.
    m = defaultdict(int)
    for r in rows:
        m[(r["journey_success"], r["outcome_correct"])] += 1
    print("\n(journey_success, outcome_correct) counts:", dict(m))


if __name__ == "__main__":
    main()
