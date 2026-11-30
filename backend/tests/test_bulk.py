"""Black-box HTTP tests for POST /api/tasks/bulk (exactly one op, atomic)."""
import bulk
from app import app

# The parent wires bulk.router into app.py; until then the suite registers it
# here (guarded so the route is never doubled once app.py includes it).
if not any(getattr(r, "path", "") == "/api/tasks/bulk" for r in app.routes):
    app.include_router(bulk.router)

MISSING_ID = "DEV-999999"
BULK_VIEWER_EMAIL = "bulkviewer@sprintflow.local"
BULK_VIEWER_PASSWORD = "Bulkviewer123!"


def _tasks_by_id(client):
    resp = client.get("/api/tasks")
    assert resp.status_code == 200, resp.text
    return {t["id"]: t for t in resp.json()}


def _two_ids(client):
    tasks = _tasks_by_id(client)
    assert len(tasks) >= 2, "seed must hold at least two tasks"
    return sorted(tasks)[:2]


def _activity(client, task_id):
    resp = client.get(f"/api/tasks/{task_id}/activity")
    assert resp.status_code == 200, resp.text
    return resp.json()


def _viewer_headers(client):
    resp = client.post(
        "/api/auth/users",
        json={
            "email": BULK_VIEWER_EMAIL,
            "name": "Bulk Viewer",
            "password": BULK_VIEWER_PASSWORD,
            "role": "viewer",
        },
    )
    assert resp.status_code in (201, 400), resp.text
    login = client.post(
        "/api/auth/login",
        json={"email": BULK_VIEWER_EMAIL, "password": BULK_VIEWER_PASSWORD},
    )
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


# ---------- happy paths (one per op) ----------

def test_bulk_set_status(client):
    ids = _two_ids(client)
    resp = client.post(
        "/api/tasks/bulk",
        json={"task_ids": ids, "op": "set_status", "status": "done"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"applied_ids": ids, "count": 2}
    after = _tasks_by_id(client)
    assert all(after[i]["status"] == "done" for i in ids)
    for tid in ids:
        trail = _activity(client, tid)
        assert any(
            e["action"] == "updated" and e["field"] == "status" and e["newValue"] == "done"
            for e in trail
        ), f"missing status trail entry for {tid}"


def test_bulk_move_sprint(client):
    ids = _two_ids(client)
    resp = client.post(
        "/api/tasks/bulk",
        json={"task_ids": ids, "op": "move_sprint", "sprint": "Sprint 15"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["count"] == 2
    after = _tasks_by_id(client)
    assert all(after[i]["sprint"] == "Sprint 15" for i in ids)
    trail = _activity(client, ids[0])
    assert any(
        e["action"] == "updated" and e["field"] == "sprint" and e["newValue"] == "Sprint 15"
        for e in trail
    )


def test_bulk_set_priority(client):
    ids = _two_ids(client)
    resp = client.post(
        "/api/tasks/bulk",
        json={"task_ids": ids, "op": "set_priority", "priority": "critical"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"applied_ids": ids, "count": 2}
    after = _tasks_by_id(client)
    assert all(after[i]["priority"] == "critical" for i in ids)


def test_bulk_add_tag(client):
    ids = _two_ids(client)
    before = _tasks_by_id(client)
    fresh = [i for i in ids if "QA" not in before[i]["tags"]] or ids
    resp = client.post(
        "/api/tasks/bulk", json={"task_ids": fresh, "op": "add_tag", "tag": "QA"}
    )
    assert resp.status_code == 200, resp.text
    after = _tasks_by_id(client)
    for tid in fresh:
        assert "QA" in after[tid]["tags"], f"QA missing on {tid}"
        assert len(after[tid]["tags"]) == len(set(after[tid]["tags"])), "tag duplicated"
    trail = _activity(client, fresh[0])
    assert any(e["action"] == "updated" and e["field"] == "tags" for e in trail)


def test_bulk_set_assignees(client):
    ids = _two_ids(client)
    team = client.get("/api/team")
    assert team.status_code == 200
    member_id = team.json()[0]["id"]
    resp = client.post(
        "/api/tasks/bulk",
        json={
            "task_ids": ids,
            "op": "set_assignees",
            "assignees": [{"type": "member", "id": member_id}],
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["count"] == 2
    after = _tasks_by_id(client)
    for tid in ids:
        refs = {(a["type"], a["id"]) for a in after[tid]["assignees"]}
        assert refs == {("member", member_id)}, f"assignees wrong on {tid}: {refs}"


# ---------- atomicity + validation ----------

def test_bulk_unknown_id_404_applies_nothing(client):
    ok_id = _two_ids(client)[0]
    before = _tasks_by_id(client)[ok_id]
    resp = client.post(
        "/api/tasks/bulk",
        json={"task_ids": [ok_id, MISSING_ID], "op": "set_status", "status": "done"},
    )
    assert resp.status_code == 404, resp.text
    assert MISSING_ID in resp.text, "404 must list the missing ids"
    after = _tasks_by_id(client)[ok_id]
    assert after == before, "valid task was touched despite the 404"


def test_bulk_unknown_tag_400_applies_nothing(client):
    ids = _two_ids(client)
    before = {i: _tasks_by_id(client)[i] for i in ids}
    resp = client.post(
        "/api/tasks/bulk",
        json={"task_ids": ids, "op": "add_tag", "tag": "No-Such-Tag"},
    )
    assert resp.status_code == 400, resp.text
    after = _tasks_by_id(client)
    assert all(after[i] == before[i] for i in ids)


def test_bulk_unknown_assignee_400_applies_nothing(client):
    ids = _two_ids(client)
    before = {i: _tasks_by_id(client)[i] for i in ids}
    resp = client.post(
        "/api/tasks/bulk",
        json={
            "task_ids": ids,
            "op": "set_assignees",
            "assignees": [{"type": "member", "id": "m-no-such-member"}],
        },
    )
    assert resp.status_code == 400, resp.text
    after = _tasks_by_id(client)
    assert all(after[i] == before[i] for i in ids)


def test_bulk_empty_ids_400(client):
    resp = client.post(
        "/api/tasks/bulk", json={"task_ids": [], "op": "set_status", "status": "done"}
    )
    assert resp.status_code == 400, resp.text


def test_bulk_101_ids_422(client):
    resp = client.post(
        "/api/tasks/bulk",
        json={"task_ids": [f"DEV-{i}" for i in range(101)], "op": "set_status", "status": "done"},
    )
    assert resp.status_code == 422, resp.text


def test_bulk_viewer_403(client):
    ids = _two_ids(client)
    headers = _viewer_headers(client)
    resp = client.post(
        "/api/tasks/bulk",
        json={"task_ids": ids, "op": "set_status", "status": "done"},
        headers=headers,
    )
    assert resp.status_code == 403, resp.text


def test_bulk_exactly_one_op(client):
    ids = _two_ids(client)
    # Missing value for the named op.
    resp = client.post("/api/tasks/bulk", json={"task_ids": ids, "op": "set_status"})
    assert resp.status_code == 422, resp.text
    # Value fields for two ops at once.
    resp = client.post(
        "/api/tasks/bulk",
        json={"task_ids": ids, "op": "set_status", "status": "done", "priority": "low"},
    )
    assert resp.status_code == 422, resp.text
