"""Shared fixtures: the mock backend in-process, with rules.py pointed at it."""
import os, sys
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("backend", "toolkits/claims_mcp", "evals"):
    sys.path.insert(0, os.path.join(ROOT, sub))


@pytest.fixture()
def backend(monkeypatch):
    monkeypatch.chdir(os.path.join(ROOT, "backend"))      # app.py loads seed.json relatively
    from fastapi.testclient import TestClient
    import app
    client = TestClient(app.app)
    client.post("/reset")
    return client


@pytest.fixture()
def rules(backend, monkeypatch):
    import rules as r

    def _get(path):
        resp = backend.get(path)
        if resp.status_code == 404:
            raise LookupError(resp.json()["detail"])
        resp.raise_for_status()
        return resp.json()

    monkeypatch.setattr(r, "_get", _get)
    return r
