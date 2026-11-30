"""Black-box tests for the GitHub integration (backend/githubint.py).

The parent wires githubint.router into app.py at merge time; until then this
module includes the router into the shared test app itself (guarded against
double registration when the suite re-imports).
"""
import hashlib
import hmac
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import githubint  # noqa: E402
from app import app  # noqa: E402

if not any(getattr(r, "path", "") == "/api/webhooks/github" for r in app.routes):
    app.include_router(githubint.router)

SECRET = "test-webhook-secret-123"


def _signed(client, payload, secret=SECRET, event="pull_request"):
    body = json.dumps(payload).encode("utf-8")
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post(
        "/api/webhooks/github",
        content=body,
        headers={
            "X-Hub-Signature-256": sig,
            "X-GitHub-Event": event,
            "Content-Type": "application/json",
        },
    )


def _merge_payload(repo="acme/widgets", number=42, merged=True, action="closed"):
    return {
        "action": action,
        "number": number,
        "repository": {"full_name": repo},
        "pull_request": {
            "number": number,
            "merged": merged,
            "base": {"repo": {"full_name": repo}},
        },
    }


# ---------- link CRUD ----------


def test_pr_crud_roundtrip(client):
    assert client.get("/api/tasks/DEV-101/prs").json() == []
    created = client.post(
        "/api/tasks/DEV-101/prs", json={"repo": "acme/widgets", "number": 42}
    )
    assert created.status_code == 201, created.text
    assert created.json() == {
        "task_id": "DEV-101",
        "repo": "acme/widgets",
        "number": 42,
        "url": "https://github.com/acme/widgets/pull/42",
    }
    # Idempotent re-link returns the same row.
    again = client.post("/api/tasks/DEV-101/prs", json={"repo": "acme/widgets", "number": 42})
    assert again.status_code == 201
    assert again.json()["url"].endswith("/pull/42")
    listed = client.get("/api/tasks/DEV-101/prs").json()
    assert len(listed) == 1 and listed[0]["number"] == 42

    removed = client.delete("/api/tasks/DEV-101/prs?repo=acme/widgets&number=42")
    assert removed.status_code == 200
    assert removed.json() == {"removed": True}
    # Idempotent: second delete reports removed:false, still 200.
    assert client.delete("/api/tasks/DEV-101/prs?repo=acme/widgets&number=42").json() == {
        "removed": False
    }
    assert client.get("/api/tasks/DEV-101/prs").json() == []


def test_pr_unknown_task_404s(client):
    assert client.get("/api/tasks/NOPE-1/prs").status_code == 404
    assert (
        client.post("/api/tasks/NOPE-1/prs", json={"repo": "a/b", "number": 1}).status_code
        == 404
    )
    assert client.delete("/api/tasks/NOPE-1/prs?repo=a/b&number=1").status_code == 404


def test_pr_validation_rejects_bad_shapes(client):
    for bad in ["noslash", "/x", "x/", "", "a/b/c", "a b/c", None, 123]:
        r = client.post("/api/tasks/DEV-101/prs", json={"repo": bad, "number": 1})
        assert r.status_code == 400, (bad, r.text)
    for bad_number in [0, -3, 1.5, "abc", True, None]:
        r = client.post("/api/tasks/DEV-101/prs", json={"repo": "a/b", "number": bad_number})
        assert r.status_code == 400, (bad_number, r.text)
    assert client.get("/api/tasks/DEV-101/prs").json() == []


def test_pr_authz(client, anon_client):
    assert anon_client.get("/api/tasks/DEV-101/prs").status_code == 401
    assert (
        anon_client.post("/api/tasks/DEV-101/prs", json={"repo": "a/b", "number": 1}).status_code
        == 401
    )
    assert anon_client.delete("/api/tasks/DEV-101/prs?repo=a/b&number=1").status_code == 401
    # Viewer (tasks.view only) can read but not write.
    client.post(
        "/api/auth/users",
        json={"email": "ghviewer@x.test", "name": "GH Viewer", "password": "Viewer123!", "role": "viewer"},
    )
    login = anon_client.post(
        "/api/auth/login", json={"email": "ghviewer@x.test", "password": "Viewer123!"}
    )
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert anon_client.get("/api/tasks/DEV-101/prs", headers=headers).status_code == 200
    assert (
        anon_client.post(
            "/api/tasks/DEV-101/prs", json={"repo": "a/b", "number": 1}, headers=headers
        ).status_code
        == 403
    )
    assert (
        anon_client.delete("/api/tasks/DEV-101/prs?repo=a/b&number=1", headers=headers).status_code
        == 403
    )


# ---------- webhook ----------


def test_webhook_merge_moves_linked_task(client, monkeypatch):
    monkeypatch.setenv("SPRINTFLOW_GITHUB_WEBHOOK_SECRET", SECRET)
    client.post("/api/tasks/DEV-106/prs", json={"repo": "acme/widgets", "number": 7})
    client.post("/api/tasks/DEV-109/prs", json={"repo": "acme/widgets", "number": 7})  # done: stays
    resp = _signed(client, _merge_payload(number=7))
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"ignored": False, "moved": ["DEV-106"]}

    tasks = {t["id"]: t for t in client.get("/api/tasks?limit=1000").json()}
    assert tasks["DEV-106"]["status"] == "in_review"
    assert tasks["DEV-109"]["status"] == "done"
    trail = client.get("/api/tasks/DEV-106/activity").json()
    assert any(
        e["action"] == "updated"
        and e["field"] == "status"
        and e["oldValue"] == "todo"
        and e["newValue"] == "in_review"
        for e in trail
    ), trail


def test_webhook_bad_signature_401(client, monkeypatch):
    monkeypatch.setenv("SPRINTFLOW_GITHUB_WEBHOOK_SECRET", SECRET)
    resp = _signed(client, _merge_payload(), secret="wrong-secret")
    assert resp.status_code == 401
    resp = client.post(
        "/api/webhooks/github",
        content=b"{}",
        headers={"X-GitHub-Event": "pull_request", "Content-Type": "application/json"},
    )
    assert resp.status_code == 401


def test_webhook_unconfigured_503(client, monkeypatch):
    monkeypatch.delenv("SPRINTFLOW_GITHUB_WEBHOOK_SECRET", raising=False)
    resp = client.post(
        "/api/webhooks/github",
        content=b"{}",
        headers={
            "X-Hub-Signature-256": "sha256=deadbeef",
            "X-GitHub-Event": "pull_request",
            "Content-Type": "application/json",
        },
    )
    assert resp.status_code == 503


def test_webhook_unmerged_action_ignored(client, monkeypatch):
    monkeypatch.setenv("SPRINTFLOW_GITHUB_WEBHOOK_SECRET", SECRET)
    client.post("/api/tasks/DEV-106/prs", json={"repo": "acme/widgets", "number": 9})
    for payload in [
        _merge_payload(number=9, action="opened", merged=False),
        _merge_payload(number=9, action="closed", merged=False),  # closed unmerged
        _merge_payload(number=999),  # merged but nothing linked
    ]:
        resp = _signed(client, payload)
        assert resp.status_code == 200
        assert resp.json()["ignored"] is True or resp.json().get("moved") == []
    # Other event types are ignored too.
    resp = _signed(client, {"zen": "hi"}, event="ping")
    assert resp.status_code == 200 and resp.json() == {"ignored": True}
    tasks = {t["id"]: t for t in client.get("/api/tasks?limit=1000").json()}
    assert tasks["DEV-106"]["status"] == "todo"
