"""Black-box HTTP tests for time tracking: /api/tasks/{id}/time + totals.

Covers the log+list round-trip, 404 on unknown tasks, 422 on bad
minutes/notes, 403 for non-owner deletes, owner/lead deletes, and the
sprint time-totals math.

NOTE: the timetracking router is wired into app.py by the parent agent at
merge time; until then this module self-registers it (guarded, so the
post-merge double-include is a no-op).
"""

from app import app

import timetracking

if not any(
    getattr(r, "path", "") == "/api/tasks/{task_id}/time" for r in app.routes
):
    app.include_router(timetracking.router)

MEMBER_A_EMAIL = "timemembera@sprintflow.local"
MEMBER_A_PASSWORD = "Timemembera123!"
MEMBER_B_EMAIL = "timememberb@sprintflow.local"
MEMBER_B_PASSWORD = "Timememberb123!"
LEAD_EMAIL = "timelead@sprintflow.local"
LEAD_PASSWORD = "Timelead123!"
VIEWER_EMAIL = "timeviewer@sprintflow.local"
VIEWER_PASSWORD = "Timeviewer123!"
MAX_NOTE = 280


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


def _member_a_headers(client):
    _ensure_user(client, MEMBER_A_EMAIL, "Time Member A", MEMBER_A_PASSWORD, "member")
    return _headers_for(client, MEMBER_A_EMAIL, MEMBER_A_PASSWORD)


def _member_b_headers(client):
    _ensure_user(client, MEMBER_B_EMAIL, "Time Member B", MEMBER_B_PASSWORD, "member")
    return _headers_for(client, MEMBER_B_EMAIL, MEMBER_B_PASSWORD)


def _lead_headers(client):
    _ensure_user(client, LEAD_EMAIL, "Time Lead", LEAD_PASSWORD, "lead")
    return _headers_for(client, LEAD_EMAIL, LEAD_PASSWORD)


def _viewer_headers(client):
    _ensure_user(client, VIEWER_EMAIL, "Time Viewer", VIEWER_PASSWORD, "viewer")
    return _headers_for(client, VIEWER_EMAIL, VIEWER_PASSWORD)


def _task_payload(**overrides):
    data = {
        "title": "Time probe",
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


# ---------- round-trip ----------


def test_log_and_list_round_trip(client):
    task = _create_task(client)
    first = client.post(
        f"/api/tasks/{task['id']}/time", json={"minutes": 90, "note": "Deep work"}
    )
    assert first.status_code == 201, first.text
    created = first.json()
    assert created["taskId"] == task["id"]
    assert created["minutes"] == 90
    assert created["note"] == "Deep work"
    assert created["user"] == "Admin"
    assert created["id"]
    assert created["loggedAt"]

    second = client.post(
        f"/api/tasks/{task['id']}/time", json={"minutes": 30}
    )
    assert second.status_code == 201, second.text
    assert second.json()["note"] == ""

    listed = client.get(f"/api/tasks/{task['id']}/time")
    assert listed.status_code == 200, listed.text
    entries = listed.json()
    assert [e["id"] for e in entries] == [created["id"], second.json()["id"]]
    assert [e["minutes"] for e in entries] == [90, 30]


def test_viewer_can_read_but_not_log(client):
    task = _create_task(client)
    log = client.post(f"/api/tasks/{task['id']}/time", json={"minutes": 15})
    assert log.status_code == 201, log.text
    viewer = _viewer_headers(client)
    listed = client.get(f"/api/tasks/{task['id']}/time", headers=viewer)
    assert listed.status_code == 200, listed.text
    assert len(listed.json()) == 1
    denied = client.post(
        f"/api/tasks/{task['id']}/time", json={"minutes": 15}, headers=viewer
    )
    assert denied.status_code == 403, denied.text


# ---------- 404 unknown task ----------


def test_unknown_task_404s(client):
    assert client.get("/api/tasks/NOPE-404/time").status_code == 404
    post = client.post("/api/tasks/NOPE-404/time", json={"minutes": 10})
    assert post.status_code == 404, post.text
    delete = client.delete("/api/tasks/NOPE-404/time/1")
    assert delete.status_code == 404, delete.text
    task = _create_task(client)
    missing = client.delete(f"/api/tasks/{task['id']}/time/424242")
    assert missing.status_code == 404, missing.text


# ---------- 422 bad payloads ----------


def test_bad_minutes_422(client):
    task = _create_task(client)
    for bad in (0, -30, 1441, 99999, "abc", None):
        resp = client.post(
            f"/api/tasks/{task['id']}/time", json={"minutes": bad}
        )
        assert resp.status_code == 422, (bad, resp.text)
    missing = client.post(f"/api/tasks/{task['id']}/time", json={"note": "no minutes"})
    assert missing.status_code == 422, missing.text
    over_note = client.post(
        f"/api/tasks/{task['id']}/time",
        json={"minutes": 10, "note": "x" * (MAX_NOTE + 1)},
    )
    assert over_note.status_code == 422, over_note.text
    # Boundary values are accepted.
    assert (
        client.post(f"/api/tasks/{task['id']}/time", json={"minutes": 1}).status_code
        == 201
    )
    assert (
        client.post(f"/api/tasks/{task['id']}/time", json={"minutes": 1440}).status_code
        == 201
    )


# ---------- delete permissions ----------


def test_non_owner_delete_403_owner_and_lead_ok(client):
    task = _create_task(client)
    headers_a = _member_a_headers(client)
    headers_b = _member_b_headers(client)
    own = client.post(
        f"/api/tasks/{task['id']}/time", json={"minutes": 25}, headers=headers_a
    )
    assert own.status_code == 201, own.text
    entry_id = own.json()["id"]

    denied = client.delete(
        f"/api/tasks/{task['id']}/time/{entry_id}", headers=headers_b
    )
    assert denied.status_code == 403, denied.text
    still = client.get(f"/api/tasks/{task['id']}/time")
    assert [e["id"] for e in still.json()] == [entry_id]

    lead_ok = client.delete(
        f"/api/tasks/{task['id']}/time/{entry_id}", headers=_lead_headers(client)
    )
    assert lead_ok.status_code == 200, lead_ok.text
    assert lead_ok.json() == {"deleted": entry_id}
    assert client.get(f"/api/tasks/{task['id']}/time").json() == []

    own2 = client.post(
        f"/api/tasks/{task['id']}/time", json={"minutes": 25}, headers=headers_a
    )
    assert own2.status_code == 201, own2.text
    owner_ok = client.delete(
        f"/api/tasks/{task['id']}/time/{own2.json()['id']}", headers=headers_a
    )
    assert owner_ok.status_code == 200, owner_ok.text


# ---------- sprint totals ----------


def test_sprint_time_totals_math(client):
    task_a = _create_task(client, title="Totals A")
    task_b = _create_task(client, title="Totals B")
    _create_task(client, title="Totals empty")
    assert (
        client.post(
            f"/api/tasks/{task_a['id']}/time", json={"minutes": 60}
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/tasks/{task_a['id']}/time", json={"minutes": 30}
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/tasks/{task_b['id']}/time", json={"minutes": 45}
        ).status_code
        == 201
    )
    resp = client.get("/api/sprints/Sprint%2014/time-totals")
    assert resp.status_code == 200, resp.text
    totals = resp.json()
    assert totals["sprint"] == "Sprint 14"
    assert totals["totalMinutes"] == 135
    by_task = {t["taskId"]: t for t in totals["tasks"]}
    assert by_task[task_a["id"]]["minutes"] == 90
    assert by_task[task_a["id"]]["entries"] == 2
    assert by_task[task_b["id"]]["minutes"] == 45
    assert by_task[task_b["id"]]["entries"] == 1


def test_sprint_time_totals_unknown_sprint_404(client):
    resp = client.get("/api/sprints/NOPE/time-totals")
    assert resp.status_code == 404, resp.text
