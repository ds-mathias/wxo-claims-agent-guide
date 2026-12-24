"""E8, productionised: outcome-graded pass^k harness around `orchestrate evaluations evaluate`.

For every trial and every case: reset the backend, run that one test, snapshot the
backend state, and grade the END STATE (evals/expected_outcomes.yaml), not the tool path.

Usage: python evals/outcome_harness.py --k 5 --suite regression --out evals/results/ci
"""
import argparse, csv, glob, json, os, shutil, subprocess, sys, time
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
    texts = []
    for path in glob.glob(f"{run_dir}/**/messages/*.messages.json", recursive=True):
        for m in json.load(open(path)):
            if m.get("role") == "assistant" and m.get("type") == "text":
                texts.append(str(m.get("content", "")))
    return "\n".join(texts)


def refresh_login(env: str | None):
    """SaaS tokens last an hour, and `evaluations evaluate` asks for the API key on a terminal
    when the token is within 10 minutes of expiry, which fails a non-interactive run.
    `orchestrate env activate` reuses a token until that same point, so log in afresh
    before every case (ADK 2.20 has no CLI flag to force it)."""
    key = os.environ.get("WO_API_KEY")
    if not (env and env != "local" and key):
        return
    for attempt in range(3):
        r = subprocess.run([sys.executable, "-c",
                            "import sys; from ibm_watsonx_orchestrate.cli.commands.environment."
                            "environment_controller import _login, activate; "
                            "_login(name=sys.argv[1], apikey=sys.argv[2]); activate(sys.argv[1], apikey=sys.argv[2])",
                            env, key], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if r.returncode == 0:
            return
        time.sleep(5 * (attempt + 1))
    print(f"warning: login to {env} failed: {r.stderr.strip()[-200:]}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--suite", default="regression", choices=["regression", "capability", "all"])
    ap.add_argument("--out", default="evals/results/e8")
    ap.add_argument("--config", default="evals/config.yaml")
    ap.add_argument("--cases", default=None, help="comma-separated case names to run (default: the whole suite)")
    ap.add_argument("--agent", default=None, help="run the suite against this agent instead of the one in the tests")
    ap.add_argument("--env", default=None, help="Orchestrate env to re-activate each trial (needs WO_API_KEY)")
    a = ap.parse_args()

    cases = load(suite=a.suite)
    if a.cases:
        cases = {c: spec for c, spec in cases.items() if c in a.cases.split(",")}
    # Never grade a previous run's files: a crash would otherwise leave the old outcomes.csv
    # for the gate, and a trial folder's old results would hide a crashed trial.
    os.makedirs(a.out, exist_ok=True)
    for old in glob.glob(f"{a.out}/outcomes.csv") + glob.glob(f"{a.out}/trial*"):
        shutil.rmtree(old) if os.path.isdir(old) else os.remove(old)
    try:
        rows = run_trials(a, cases)
    except requests.RequestException as e:
        # Without the backend nothing can be reset or graded: stop, and write no results.
        sys.exit(f"ERROR: cannot reach the backend at {BACKEND} ({e.__class__.__name__}); no results written")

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


def run_trials(a, cases) -> list:
    rows = []
    for trial in range(1, a.k + 1):
        for case, spec in cases.items():
            refresh_login(a.env)   # per case: a slow trial can outlast the one-hour token
            test_file = f"{TEST_DIRS[spec['suite']]}/{case}.json"
            base = {"case": case, "suite": spec["suite"], "rules": " ".join(spec.get("rules", [])),
                    "trial": trial}
            if not os.path.isfile(test_file):
                # Never let a missing test pass vacuously.
                print(f"ERROR: {test_file} not found; counting {case} as FAIL")
                rows.append({**base, "outcome_correct": False, "journey_success": None,
                             "evidence": f"missing test file {test_file}"})
                continue
            # The case's customer: tools read it from the session (runtime_context); the mock
            # identity provider signs the test user in as the same customer for MCP tools.
            customer = json.load(open(test_file)).get("runtime_context", {}).get("customer_id")
            requests.post(f"{BACKEND}/reset", json={"signed_in_as": customer}, timeout=10)
            run_dir = f"{a.out}/trial{trial}/{case}"
            if a.agent:   # same cases, another agent (E4 MCP, E11 LangGraph)
                os.makedirs(run_dir, exist_ok=True)
                test = json.load(open(test_file))
                test_file = f"{run_dir}/{case}.json"
                json.dump({**test, "agent": a.agent}, open(test_file, "w"), indent=2)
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
    return rows


if __name__ == "__main__":
    main()
