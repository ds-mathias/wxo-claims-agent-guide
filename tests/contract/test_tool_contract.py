"""Tier 2: the tool contract. A docstring or parameter change is a prompt change for the model,
so it must be approved on purpose (snapshot update) and then pass the agent evals."""
import json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_tool_contract_matches_snapshot():
    out = subprocess.run([sys.executable, "evals/manifest.py", "contract", "--check"],
                         cwd=ROOT, capture_output=True, text=True)
    assert out.returncode == 0, out.stdout


def test_every_write_tool_documents_its_guard():
    """Write tools must tell the model their limits; the code enforces them anyway."""
    contract = json.load(open(os.path.join(ROOT, "evals/contracts/tools.snapshot.json")))
    for name, spec in contract.items():
        if name.endswith("::issue_payout"):
            assert "5000" in spec["doc"], f"{name} no longer states the R3 limit"
