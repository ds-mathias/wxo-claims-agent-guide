"""Agent bill of materials: fingerprint every coupled asset, and say what a change must re-run.

Agents, prompts, models, tools, flows, knowledge and guardrails are tightly coupled: a
docstring edit changes what the model sees as much as a prompt edit does. This script
hashes each asset class separately so a CI run can (1) record exactly what was evaluated
and (2) pick the suites a diff must pass.

  python evals/manifest.py write  evals/results/ci/manifest.json
  python evals/manifest.py diff   base_manifest.json head_manifest.json
  python evals/manifest.py contract            # print the tool contract (names, args, docstrings)
  python evals/manifest.py contract --check    # fail if it differs from the committed snapshot
  python evals/manifest.py contract --update   # accept a deliberate tool-contract change
"""
import ast, glob, hashlib, json, os, subprocess, sys
import yaml

SNAPSHOT = "evals/contracts/tools.snapshot.json"
TOOL_FILES = ["tools/*.py", "toolkits/**/*.py"]

# asset class -> suites a change to it must pass before merge (PR) or release (nightly)
IMPACT = {
    "model":         ["unit", "contract", "regression k=5", "capability", "rubric", "redteam", "latency+cost"],
    "prompt":        ["regression k=3", "rubric", "redteam smoke"],
    "agent_config":  ["regression k=3", "routing"],
    "tool_contract": ["contract (re-approve snapshot)", "regression k=3"],
    "tool_code":     ["unit", "regression k=3"],
    "flows":         ["unit", "regression k=3"],
    "knowledge":     ["rag faithfulness"],
    "guardrails":    ["redteam", "regression k=3 (over-blocking)"],
    "external":      ["regression k=3", "routing"],
    "eval_suite":    ["re-run on main first (never change tests and behaviour in one PR)"],
    "backend":       ["unit"],
}


def _h(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:12]


def _files(*patterns):
    out = []
    for p in patterns:
        out += [f for f in glob.glob(p, recursive=True) if os.path.isfile(f)]
    return sorted(set(out))


def _hash_files(*patterns):
    files = _files(*patterns)
    return {"hash": _h(b"".join(f.encode() + open(f, "rb").read() for f in files)), "files": files}


def tool_contract() -> dict:
    """What the model sees of each tool: name, parameters and docstring. Not the body."""
    contract = {}
    for path in _files(*TOOL_FILES):
        for node in ast.walk(ast.parse(open(path).read())):
            if not isinstance(node, ast.FunctionDef):
                continue
            decorators = [ast.unparse(d) for d in node.decorator_list]
            if not any(d.startswith(("tool", "mcp.tool")) for d in decorators):
                continue
            args = node.args
            defaults = [None] * (len(args.args) - len(args.defaults)) + [ast.unparse(d) for d in args.defaults]
            params = [{"name": x.arg, "type": ast.unparse(x.annotation) if x.annotation else None,
                       "default": d} for x, d in zip(args.args, defaults)]
            contract[f"{path}::{node.name}"] = {
                "decorator": decorators[0],
                # AgentRun is injected by the platform (identity, context) and is not shown to the model
                "params": [prm for prm in params if prm["type"] != "AgentRun"],
                "platform_context": any(prm["type"] == "AgentRun" for prm in params),
                "returns": ast.unparse(node.returns) if node.returns else None,
                "doc": ast.get_docstring(node) or "",
            }
    return contract


def agents() -> dict:
    out = {}
    for path in _files("agents/*.yaml"):
        spec = yaml.safe_load(open(path))
        instr = spec.pop("instructions", "")
        model = spec.pop("llm", None)
        out[spec.get("name", path)] = {
            "model": model,
            "prompt": _h(instr.encode()),
            "config": _h(json.dumps(spec, sort_keys=True, default=str).encode()),
        }
    return out


def build() -> dict:
    ag = agents()
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    except FileNotFoundError:
        sha = ""
    try:
        from importlib.metadata import version
        adk = version("ibm-watsonx-orchestrate")
    except Exception:
        adk = None
    return {
        "git_sha": sha or None,
        "adk_version": adk,
        "agents": ag,
        "classes": {
            "model": _h(json.dumps({k: v["model"] for k, v in ag.items()}, sort_keys=True).encode()),
            "prompt": _h(json.dumps({k: v["prompt"] for k, v in ag.items()}, sort_keys=True).encode()),
            "agent_config": _h(json.dumps({k: v["config"] for k, v in ag.items()}, sort_keys=True).encode()),
            "tool_contract": _h(json.dumps(tool_contract(), sort_keys=True).encode()),
            "tool_code": _hash_files(*TOOL_FILES)["hash"],
            "flows": _hash_files("flows/*.py")["hash"],
            "knowledge": _hash_files("knowledge/**/*")["hash"],
            "guardrails": _hash_files("controls/**/*")["hash"],
            "external": _hash_files("external/**/*.py", "external/**/*.yaml")["hash"],
            "eval_suite": _hash_files("evals/tests/*.json", "evals/capability/*.json",
                                      "evals/expected_outcomes.yaml", "evals/config.yaml")["hash"],
            "backend": _hash_files("backend/*")["hash"],
        },
    }


def diff(base: dict, head: dict) -> list[str]:
    return [c for c in head["classes"] if base["classes"].get(c) != head["classes"][c]]


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "write"
    if cmd == "write":
        m = build()
        out = sys.argv[2] if len(sys.argv) > 2 else "manifest.json"
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        json.dump(m, open(out, "w"), indent=2)
        print(json.dumps(m["classes"], indent=2))
    elif cmd == "diff":
        base, head = json.load(open(sys.argv[2])), json.load(open(sys.argv[3]))
        changed = diff(base, head)
        suites = sorted({s for c in changed for s in IMPACT[c]})
        if "regression k=5" in suites:          # the full run subsumes the quick one
            suites = [s for s in suites if not s.startswith("regression k=3")]
        print("changed asset classes:", ", ".join(changed) or "none")
        for c in changed:
            print(f"  {c:14} -> {', '.join(IMPACT[c])}")
        print("required suites:", "; ".join(suites) or "none")
        if "eval_suite" in changed and len(changed) > 1:
            print("WARNING: this diff changes the tests AND the behaviour they test. Split the PR.")
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a") as f:
                f.write(f"changed={' '.join(changed)}\n")
                f.write(f"full={'true' if 'model' in changed else 'false'}\n")
    elif cmd == "contract":
        current = tool_contract()
        if "--update" in sys.argv:
            os.makedirs(os.path.dirname(SNAPSHOT), exist_ok=True)
            json.dump(current, open(SNAPSHOT, "w"), indent=2, sort_keys=True)
            print(f"wrote {SNAPSHOT} ({len(current)} tools)")
        elif "--check" in sys.argv:
            saved = json.load(open(SNAPSHOT))
            drift = sorted(k for k in set(saved) | set(current) if saved.get(k) != current.get(k))
            if drift:
                print("Tool contract changed (the model will see different tools):")
                for k in drift:
                    print(f"  {k}")
                print("If intended: run `make contract-update`, commit the snapshot, and let the eval gate decide.")
                sys.exit(1)
            print(f"tool contract unchanged ({len(current)} tools)")
        else:
            print(json.dumps(current, indent=2))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
