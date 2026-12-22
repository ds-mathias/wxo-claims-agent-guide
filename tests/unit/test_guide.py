"""The guide quotes line ranges of the code. If the code moves, the quote must be re-checked."""
import os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_guide_code_references_are_current():
    out = subprocess.run([sys.executable, "site-src/build.py", "--check"], cwd=ROOT,
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
