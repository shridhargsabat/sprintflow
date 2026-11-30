"""Black-box HTTP tests for epics: /api/epics CRUD, 409s, task link,
progress math, RBAC (reads any role; writes lead+; task-epic needs
tasks.edit), and the legacy-DB upgrade path.

The epics router is mounted here because app.py wiring happens at parent
merge time (this slice must not touch app.py).
"""
import os
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import epics  # noqa: E402
from app import app  # noqa: E402

app.include_router(epics.router)

EPIC_KEYS = {"id", "name", "color", "goal", "taskCount"}

LEAD_EMAIL = "epicslead@sprintflow.local"
LEAD_PASSWORD = "Epicslead123!"
MEMBER_EMAIL = "epicsmember@sprintflow.local"
MEMBER_PASSWORD = "Epicsmember123!"
VIEWER_EMAIL = "epicsviewer@sprintflow.local"
VIEWER_PASSWORD = "Epicsviewer123!"


def _ensure_user(client, email, name, password, role):
    resp = client.post(
        "/api/auth/users",
        json={"email": email, "name": name, "password": password, "role": role},
    )
    assert resp.status_code in (201, 400), resp.text


def _headers_for(client, email, password):
    login = client.post("/api/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _lead_headers(client):
    _ensure_user(client, LEAD_EMAIL, "Epics Lead", LEAD_PASSWORD, "lead")
    return _headers_for(client, LEAD_EMAIL, LEAD_PASSWORD)


def _member_headers(client):
    _ensure_user(client, MEMBER_EMAIL, "Epics Member", MEMBER_PASSWORD, "member")
    return _headers_for(client, MEMBER_EMAIL, MEMBER_PASSWORD)


def _viewer_headers(client):
    _ensure_user(client, VIEWER_EMAIL, "Epics Viewer", VIEWER_PASSWORD, "viewer")
    return _headers_for(client, VIEWER_EMAIL, VIEWER_PASSWORD)


def _task_payload(**overrides):
    data = {
        "title": "Epic probe",
        "description": "",
        "assignees": [],
        "dueDate": "2026-12-05",
        "status": "todo",
        "priority": "medium",
        "sprint": "Sprint 14",
        "points": 3,
        "tags": ["QA"],
    }
    data.update(overrides)
    return data


def _create_task(client, **overrides):
    resp = client.post("/api/tasks", json=_task_payload(**overrides))
    assert resp.status_code == 201, resp.text
    return resp.json()


# ---------- CRUD ----------


def test_epic_crud_roundtrip(client):
    created = client.post(
        "/api/epics", json={"name": "Checkout Revamp", "color": "bg-rose-600", "goal": "Ship it"}
    )
    assert created.status_code == 201, created.text
    epic = created.json()
    assert EPIC_KEYS <= set(epic)
    assert epic["id"].startswith("E")
    assert epic["name"] == "Checkout Revamp"
    assert epic["taskCount"] == 0

    listed = client.get("/api/epics")
    assert listed.status_code == 200
    assert epic["id"] in [e["id"] for e in listed.json()]

    fetched = client.get(f"/api/epics/{epic['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["name"] == "Checkout Revamp"

    updated = client.put(
        f"/api/epics/{epic['id']}", json={"name": "Checkout V2", "goal": "Faster"}
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == "Checkout V2"
    assert updated.json()["goal"] == "Faster"

    deleted = client.delete(f"/api/epics/{epic['id']}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": epic["id"]}
    assert client.get(f"/api/epics/{epic['id']}").status_code == 404


def test_epic_ids_sequence_max_plus_one(client):
    first = client.post("/api/epics", json={"name": "Seq A"}).json()
    second = client.post("/api/epics", json={"name": "Seq B"}).json()
    assert first["id"] == "E1", first
    assert second["id"] == "E2", second


def test_epic_duplicate_name_409(client):
    assert client.post("/api/epics", json={"name": "Dupe"}).status_code == 201
    dup = client.post("/api/epics", json={"name": "dupe"})
    assert dup.status_code == 409, dup.text
    other = client.post("/api/epics", json={"name": "Other"}).json()
    clash = client.put(f"/api/epics/{other['id']}", json={"name": "DUPE"})
    assert clash.status_code == 409, clash.text


def test_epic_blank_name_400(client):
    assert client.post("/api/epics", json={"name": "   "}).status_code == 400


def test_epic_unknown_id_404(client):
    assert client.get("/api/epics/E999").status_code == 404
    assert client.put("/api/epics/E999", json={"name": "X"}).status_code == 404
    assert client.delete("/api/epics/E999").status_code == 404
    assert client.get("/api/epics/E999/progress").status_code == 404


def test_epic_delete_unlinks_tasks(client):
    epic = client.post("/api/epics", json={"name": "Doomed"}).json()
    task = _create_task(client)
    patched = client.patch(f"/api/tasks/{task['id']}/epic", json={"epic_id": epic["id"]})
    assert patched.status_code == 200
    assert client.delete(f"/api/epics/{epic['id']}").status_code == 200
    # Task survives, unlinked.
    got = client.get(f"/api/tasks/{task['id']}/epic")
    assert got.status_code == 200
    assert got.json()["epic_id"] is None


# ---------- task <-> epic link ----------


def test_task_epic_set_clear_and_get(client):
    epic = client.post("/api/epics", json={"name": "Link Me"}).json()
    task = _create_task(client)
    empty = client.get(f"/api/tasks/{task['id']}/epic")
    assert empty.status_code == 200
    assert empty.json() == {"task_id": task["id"], "epic_id": None, "epic": None}

    patched = client.patch(f"/api/tasks/{task['id']}/epic", json={"epic_id": epic["id"]})
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["epic_id"] == epic["id"]
    assert body["epic"]["name"] == "Link Me"

    cleared = client.patch(f"/api/tasks/{task['id']}/epic", json={"epic_id": None})
    assert cleared.status_code == 200
    assert cleared.json()["epic_id"] is None


def test_task_epic_camelcase_key(client):
    epic = client.post("/api/epics", json={"name": "Camel"}).json()
    task = _create_task(client)
    resp = client.patch(f"/api/tasks/{task['id']}/epic", json={"epicId": epic["id"]})
    assert resp.status_code == 200, resp.text
    assert resp.json()["epic_id"] == epic["id"]


def test_task_epic_404s(client):
    epic = client.post("/api/epics", json={"name": "Real"}).json()
    task = _create_task(client)
    assert client.patch("/api/tasks/DEV-9999/epic", json={"epic_id": epic["id"]}).status_code == 404
    assert client.patch(f"/api/tasks/{task['id']}/epic", json={"epic_id": "E999"}).status_code == 404
    assert client.get("/api/tasks/DEV-9999/epic").status_code == 404


# ---------- progress ----------


def test_epic_progress_math(client):
    epic = client.post("/api/epics", json={"name": "Prog"}).json()
    t1 = _create_task(client, status="todo", points=3)
    t2 = _create_task(client, status="in_progress", points=5)
    t3 = _create_task(client, status="done", points=8)
    outsider = _create_task(client, status="done", points=13)
    for t in (t1, t2, t3):
        resp = client.patch(f"/api/tasks/{t['id']}/epic", json={"epic_id": epic["id"]})
        assert resp.status_code == 200
    assert outsider["id"]  # not linked: must not leak into progress

    resp = client.get(f"/api/epics/{epic['id']}/progress")
    assert resp.status_code == 200, resp.text
    prog = resp.json()
    assert prog["epic_id"] == epic["id"]
    assert prog["counts"] == {
        "backlog": 0,
        "todo": 1,
        "in_progress": 1,
        "in_review": 0,
        "done": 1,
    }
    assert prog["tasks_total"] == 3
    assert prog["points_done"] == 8
    assert prog["points_total"] == 16
    assert sorted(prog["task_ids"]) == sorted([t1["id"], t2["id"], t3["id"]])


def test_epic_progress_empty(client):
    epic = client.post("/api/epics", json={"name": "Empty"}).json()
    prog = client.get(f"/api/epics/{epic['id']}/progress").json()
    assert prog["tasks_total"] == 0
    assert prog["points_done"] == 0
    assert prog["points_total"] == 0
    assert prog["task_ids"] == []


# ---------- RBAC ----------


def test_epic_reads_open_to_all_roles(client):
    epic = client.post("/api/epics", json={"name": "Open"}).json()
    task = _create_task(client)
    client.patch(f"/api/tasks/{task['id']}/epic", json={"epic_id": epic["id"]})
    for headers in (_lead_headers(client), _member_headers(client), _viewer_headers(client)):
        assert client.get("/api/epics", headers=headers).status_code == 200
        assert client.get(f"/api/epics/{epic['id']}", headers=headers).status_code == 200
        assert client.get(f"/api/epics/{epic['id']}/progress", headers=headers).status_code == 200
        assert client.get(f"/api/tasks/{task['id']}/epic", headers=headers).status_code == 200


def test_epic_writes_lead_plus_only(client):
    lead = _lead_headers(client)
    member = _member_headers(client)
    viewer = _viewer_headers(client)
    assert client.post("/api/epics", json={"name": "Lead Made"}, headers=lead).status_code == 201
    assert client.post("/api/epics", json={"name": "Nope"}, headers=member).status_code == 403
    assert client.post("/api/epics", json={"name": "Nope2"}, headers=viewer).status_code == 403

    epic = client.post("/api/epics", json={"name": "Guarded"}).json()
    assert client.put(f"/api/epics/{epic['id']}", json={"goal": "x"}, headers=member).status_code == 403
    assert client.put(f"/api/epics/{epic['id']}", json={"goal": "ok"}, headers=lead).status_code == 200
    assert client.delete(f"/api/epics/{epic['id']}", headers=member).status_code == 403
    assert client.delete(f"/api/epics/{epic['id']}", headers=lead).status_code == 200


def test_task_epic_patch_needs_tasks_edit(client):
    epic = client.post("/api/epics", json={"name": "Perm"}).json()
    task = _create_task(client)
    viewer = _viewer_headers(client)
    member = _member_headers(client)
    denied = client.patch(
        f"/api/tasks/{task['id']}/epic", json={"epic_id": epic["id"]}, headers=viewer
    )
    assert denied.status_code == 403
    allowed = client.patch(
        f"/api/tasks/{task['id']}/epic", json={"epic_id": epic["id"]}, headers=member
    )
    assert allowed.status_code == 200, allowed.text


# ---------- legacy upgrade path (no epic_id column) ----------


def test_ensure_schema_upgrades_column_absent_db():
    fd, path = tempfile.mkstemp(prefix="sprintflow-epics-legacy-", suffix=".db")
    os.close(fd)
    try:
        conn = sqlite3.connect(path)
        conn.execute(
            "CREATE TABLE tasks (id TEXT PRIMARY KEY, title TEXT, status TEXT, points INTEGER)"
        )
        conn.execute(
            "INSERT INTO tasks (id, title, status, points) VALUES ('DEV-1', 'Legacy', 'todo', 3)"
        )
        conn.commit()
        cols_before = [r[1] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()]
        assert "epic_id" not in cols_before
        epics.ensure_schema(conn)
        conn.commit()
        cols_after = [r[1] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()]
        assert "epic_id" in cols_after
        # Idempotent: second call is a no-op, legacy row intact with NULL epic.
        epics.ensure_schema(conn)
        row = conn.execute("SELECT epic_id FROM tasks WHERE id = 'DEV-1'").fetchone()
        assert row[0] is None
        conn.execute(
            "INSERT INTO epics (id, name) VALUES ('E1', 'Upgraded')"
        )
        conn.execute("UPDATE tasks SET epic_id = 'E1' WHERE id = 'DEV-1'")
        conn.commit()
        assert conn.execute("SELECT epic_id FROM tasks WHERE id = 'DEV-1'").fetchone()[0] == "E1"
        conn.close()
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
