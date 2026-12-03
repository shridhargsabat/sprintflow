"""Black-box tests for POST /api/assist/proofread."""
import io
import json


def _llm_ok(monkeypatch, corrected="Fixed text."):
    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self):
            return json.dumps({"choices": [{"message": {"content": corrected}}]}).encode()
        @property
        def status(self): return 200
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: Resp())


def test_proofread_happy_path(client, monkeypatch):
    monkeypatch.setenv("SPRINTFLOW_LLM_API_KEY", "test-key")
    _llm_ok(monkeypatch, "This is fixed.")
    r = client.post("/api/assist/proofread", json={"text": "This is broke."})
    assert r.status_code == 200, r.text
    assert r.json() == {"corrected": "This is fixed."}


def test_proofread_empty_text_422(client):
    r = client.post("/api/assist/proofread", json={"text": ""})
    assert r.status_code == 422


def test_proofread_too_long_422(client):
    r = client.post("/api/assist/proofread", json={"text": "x" * 2001})
    assert r.status_code == 422


def test_proofread_no_key_503(client, monkeypatch):
    monkeypatch.delenv("SPRINTFLOW_LLM_API_KEY", raising=False)
    r = client.post("/api/assist/proofread", json={"text": "hello"})
    assert r.status_code == 503


def test_proofread_llm_down_502(client, monkeypatch):
    import urllib.error
    monkeypatch.setenv("SPRINTFLOW_LLM_API_KEY", "test-key")
    def boom(*a, **k): raise urllib.error.URLError("down")
    monkeypatch.setattr("urllib.request.urlopen", boom)
    r = client.post("/api/assist/proofread", json={"text": "hello"})
    assert r.status_code == 502


def test_proofread_requires_auth():
    from fastapi.testclient import TestClient
    from app import app
    with TestClient(app) as c:
        r = c.post("/api/assist/proofread", json={"text": "hello"})
    assert r.status_code in (401, 403)
