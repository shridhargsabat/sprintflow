"""Black-box HTTP tests for GET /api/sprints/velocity (read-only trend).

Per-sprint list of id + name + date range + status + committed_points +
completed_points + carryover_points. Committed/completed mirror the
per-sprint report math (points currently in the sprint); carryover is the
unfinished points at close (0 for open sprints): moved-out points plus
remaining-unfinished points, deduped by task id so a task moved out and
back before close counts once.

Seed sprints are date-sensitive (auto-close past their window), so every
exact-numbers assertion below targets freshly created sprints with
future-relative windows, found by id in the returned list.
"""
from datetime import date, timedelta
from typing import Any, Dict, List, Optional


def _velocity(client) -> List[Dict[str, Any]]:
    resp = client.get("/api/sprints/velocity")
    assert resp.status_code == 200, resp.text
    return resp.json()


def _by_id(entries: List[Dict[str, Any]], sprint_id: str) -> Dict[str, Any]:
    for entry in entries:
        if entry["id"] == sprint_id:
            return entry
    raise AssertionError(f"sprint {sprint_id!r} missing from velocity: {[e['id'] for e in entries]}")


def _future(offset_days: int) -> str:
    return (date.today() + timedelta(days=offset_days)).isoformat()


def _create_sprint(client, name: str, offset_days: int) -> Dict[str, Any]:
    resp = client.post(
        "/api/sprints",
        json={"name": name, "startDate": _future(offset_days), "lengthDays": 5},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_task(
    client,
    sprint: str,
    status: str,
    points: int,
    title: str = "Velocity probe task",
) -> Dict[str, Any]:
    resp = client.post(
        "/api/tasks",
        json={
            "title": title,
            "description": "",
            "assignees": [],
            "dueDate": _future(7),
            "status": status,
            "priority": "medium",
            "sprint": sprint,
            "points": points,
            "tags": [],
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _move_task(client, task_id: str, sprint: str) -> Dict[str, Any]:
    """Full-payload PUT that re-points one task at another sprint (logs trail)."""
    task = {t["id"]: t for t in client.get("/api/tasks").json()}[task_id]
    payload = {
        "title": task["title"],
        "description": task.get("description", ""),
        "assignees": [{"type": a["type"], "id": a["id"]} for a in task.get("assignees", [])],
        "dueDate": task["dueDate"],
        "status": task["status"],
        "priority": task["priority"],
        "sprint": sprint,
        "points": task["points"],
        "tags": task.get("tags", []),
    }
    resp = client.put(f"/api/tasks/{task_id}", json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _seed_pair(client) -> tuple:
    """Two future sprints with tasks in mixed states; returns (v1_id, v2_id)."""
    v1 = _create_sprint(client, "Velocity One", 30)["id"]
    v2 = _create_sprint(client, "Velocity Two", 60)["id"]
    _create_task(client, v1, "done", 5, "V1 done five")
    _create_task(client, v1, "done", 3, "V1 done three")
    _create_task(client, v1, "in_progress", 8, "V1 doing eight")
    _create_task(client, v1, "todo", 2, "V1 todo two")
    _create_task(client, v2, "backlog", 5, "V2 backlog five")
    _create_task(client, v2, "todo", 1, "V2 todo one")
    return v1, v2


def test_velocity_seed_pair_exact_numbers_and_shape(client):
    v1, v2 = _seed_pair(client)
    entries = _velocity(client)

    first = _by_id(entries, v1)
    assert first["name"] == "Velocity One"
    assert first["startDate"] == _future(30)
    assert isinstance(first["endDate"], str) and first["endDate"] > first["startDate"]
    assert first["status"] in ("planned", "active")
    assert first["committed_points"] == 18
    assert first["completed_points"] == 8
    assert first["carryover_points"] == 0  # open sprint: never carries over

    second = _by_id(entries, v2)
    assert second["committed_points"] == 6
    assert second["completed_points"] == 0
    assert second["carryover_points"] == 0

    # Exact contract keys (superset-safe: required keys must all exist).
    for entry in (first, second):
        for key in (
            "id", "name", "startDate", "endDate", "status",
            "committed_points", "completed_points", "carryover_points",
        ):
            assert key in entry, f"velocity entry missing {key!r}: {sorted(entry)}"


def test_velocity_carryover_on_close_with_rollover(client):
    v1, v2 = _seed_pair(client)
    resp = client.post(f"/api/sprints/{v1}/close", json={"rolloverTo": v2})
    assert resp.status_code == 200, resp.text

    entries = _velocity(client)
    closed = _by_id(entries, v1)
    assert closed["status"] == "closed"
    assert closed["completed_points"] == 8  # done tasks stay put
    assert closed["committed_points"] == 8  # only done tasks remain in the sprint
    assert closed["carryover_points"] == 10  # 8 + 2 unfinished moved out

    target = _by_id(entries, v2)
    assert target["status"] in ("planned", "active")
    assert target["committed_points"] == 6 + 10
    assert target["completed_points"] == 0
    assert target["carryover_points"] == 0


def test_velocity_carryover_on_close_without_rollover(client):
    v1, _v2 = _seed_pair(client)
    assert client.post(f"/api/sprints/{v1}/close", json={}).status_code == 200

    closed = _by_id(_velocity(client), v1)
    assert closed["status"] == "closed"
    # Unfinished tasks stay in the sprint (dropped to backlog status).
    assert closed["committed_points"] == 18
    assert closed["completed_points"] == 8
    assert closed["carryover_points"] == 10


def test_velocity_move_out_and_back_counts_carryover_once(client):
    v1 = _create_sprint(client, "Velocity Solo", 30)["id"]
    v2 = _create_sprint(client, "Velocity Next", 60)["id"]
    task = _create_task(client, v1, "todo", 5, "V1 roamer five")
    _create_task(client, v1, "done", 3, "V1 done three")
    _move_task(client, task["id"], v2)
    _move_task(client, task["id"], v1)  # back home before close

    assert client.post(f"/api/sprints/{v1}/close", json={}).status_code == 200
    closed = _by_id(_velocity(client), v1)
    assert closed["status"] == "closed"
    assert closed["committed_points"] == 8
    assert closed["completed_points"] == 3
    # In both movedOut and remainingUnfinished — counted once, not 5 + 5.
    assert closed["carryover_points"] == 5


def test_velocity_open_sprint_move_out_is_not_carryover(client):
    v1, v2 = _seed_pair(client)
    roamer = _create_task(client, v1, "todo", 5, "V1 roamer five")
    _move_task(client, roamer["id"], v2)  # leaves, stays out; both sprints open

    entries = _velocity(client)
    assert _by_id(entries, v1)["carryover_points"] == 0
    assert _by_id(entries, v2)["carryover_points"] == 0
    assert _by_id(entries, v1)["committed_points"] == 18
    assert _by_id(entries, v2)["committed_points"] == 6 + 5


def test_velocity_requires_auth(anon_client):
    resp = anon_client.get("/api/sprints/velocity")
    assert resp.status_code == 401


def test_velocity_readable_by_viewer_role(client):
    created = client.post(
        "/api/auth/users",
        json={
            "email": "vel-viewer@example.com",
            "name": "Vel Viewer",
            "password": "Viewer123!",
            "role": "viewer",
        },
    )
    assert created.status_code == 201, created.text
    login = client.post(
        "/api/auth/login",
        json={"email": "vel-viewer@example.com", "password": "Viewer123!"},
    )
    assert login.status_code == 200, login.text

    # Same app, viewer-scoped token (Authorization header swapped temporarily).
    old = client.headers.get("Authorization")
    try:
        client.headers.update({"Authorization": f"Bearer {login.json()['access_token']}"})
        resp = client.get("/api/sprints/velocity")
        assert resp.status_code == 200, resp.text
        assert isinstance(resp.json(), list)
    finally:
        if old is not None:
            client.headers.update({"Authorization": old})


def test_velocity_is_read_only(client):
    assert client.get("/api/sprints/velocity").status_code == 200
    before_tasks = client.get("/api/tasks").json()
    before_sprints = client.get("/api/sprints").json()
    assert client.get("/api/sprints/velocity").status_code == 200
    assert client.get("/api/tasks").json() == before_tasks
    assert client.get("/api/sprints").json() == before_sprints


def test_velocity_empty_sprint_zeros(client):
    v1 = _create_sprint(client, "Velocity Empty", 30)["id"]
    entry = _by_id(_velocity(client), v1)
    assert entry["committed_points"] == 0
    assert entry["completed_points"] == 0
    assert entry["carryover_points"] == 0
