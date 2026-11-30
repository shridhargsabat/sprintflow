"""Black-box HTTP tests for sprint goals + capacity planning (P0).

Backend contract:
- PUT /api/sprints/{id} accepts goal (max 280 chars, 422 when over-long);
  omitted keeps the stored goal, explicit null or blank clears to NULL.
- GET /api/sprints (and the report header) include goal.
- GET /api/sprints/{id}/report gains commitment stats: committed_points
  (all points currently in the sprint), completed_points (done points),
  and load: per-assignee [{type, id, name, assigned_points, capacity}]
  with capacity joined from team capacity where the assignee is a member.
"""
import sqlite3

import db as db_lib

GOAL = "Ship the SSO cutover with zero customer-facing downtime"
LONG_280 = "g" * 280
LONG_281 = "g" * 281


def _sprint_by_id(client, sprint_id):
    resp = client.get("/api/sprints")
    assert resp.status_code == 200
    return next(s for s in resp.json() if s["id"] == sprint_id)


def _report(client, sprint_id):
    resp = client.get(f"/api/sprints/{sprint_id}/report")
    assert resp.status_code == 200, resp.text
    return resp.json()


def _make_task(client, title, sprint, points, assignees):
    resp = client.post(
        "/api/tasks",
        json={
            "title": title,
            "dueDate": "2026-12-06",
            "sprint": sprint,
            "points": points,
            "assignees": assignees,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


# ---------- goal ----------


def test_goal_round_trip_put_get_and_report_header(client):
    resp = client.put("/api/sprints/Sprint 14", json={"goal": GOAL})
    assert resp.status_code == 200
    assert resp.json()["goal"] == GOAL

    assert _sprint_by_id(client, "Sprint 14")["goal"] == GOAL
    assert _report(client, "Sprint 14")["sprint"]["goal"] == GOAL


def test_goal_blank_clears_to_null(client):
    assert client.put("/api/sprints/Sprint 14", json={"goal": GOAL}).status_code == 200
    resp = client.put("/api/sprints/Sprint 14", json={"goal": "   "})
    assert resp.status_code == 200
    assert resp.json()["goal"] is None
    assert _sprint_by_id(client, "Sprint 14")["goal"] is None


def test_goal_explicit_null_clears_to_null(client):
    assert client.put("/api/sprints/Sprint 14", json={"goal": GOAL}).status_code == 200
    resp = client.put("/api/sprints/Sprint 14", json={"goal": None})
    assert resp.status_code == 200
    assert resp.json()["goal"] is None


def test_goal_omitted_keeps_existing(client):
    assert client.put("/api/sprints/Sprint 14", json={"goal": GOAL}).status_code == 200
    resp = client.put("/api/sprints/Sprint 14", json={"lengthDays": 10})
    assert resp.status_code == 200
    assert resp.json()["goal"] == GOAL
    assert _sprint_by_id(client, "Sprint 14")["goal"] == GOAL


def test_goal_over_long_422_and_boundary_280_ok(client):
    resp = client.put("/api/sprints/Sprint 14", json={"goal": LONG_281})
    assert resp.status_code == 422
    # Rejected write leaves the stored goal untouched.
    assert _sprint_by_id(client, "Sprint 14")["goal"] is None

    resp = client.put("/api/sprints/Sprint 14", json={"goal": LONG_280})
    assert resp.status_code == 200
    assert resp.json()["goal"] == LONG_280


def test_goal_stored_stripped(client):
    resp = client.put("/api/sprints/Sprint 14", json={"goal": "  padded goal  "})
    assert resp.status_code == 200
    assert resp.json()["goal"] == "padded goal"


def test_goal_unknown_sprint_404(client):
    resp = client.put("/api/sprints/Sprint 999", json={"goal": GOAL})
    assert resp.status_code == 404


def test_goal_seed_default_none(client):
    assert _sprint_by_id(client, "Sprint 14")["goal"] is None
    assert _sprint_by_id(client, "Sprint 15")["goal"] is None


# ---------- commitment stats + load ----------


def test_commitment_stats_seed_math(client):
    report = _report(client, "Sprint 14")
    assert report["committed_points"] == 47
    assert report["completed_points"] == 11
    assert report["committed_points"] == report["totals"]["points"]
    assert report["completed_points"] == report["completed"]["points"]


def test_load_math_two_members_controlled_sprint(client):
    created = client.post(
        "/api/sprints", json={"name": "Goal Load 1", "startDate": "2026-12-21"}
    )
    assert created.status_code == 201
    sid = created.json()["id"]

    _make_task(client, "Load A1", sid, 5, [{"type": "member", "id": "m1"}])
    _make_task(client, "Load A2", sid, 8, [{"type": "member", "id": "m1"}])
    _make_task(client, "Load B1", sid, 3, [{"type": "member", "id": "m2"}])

    report = _report(client, sid)
    assert report["committed_points"] == 16
    assert report["completed_points"] == 0
    by_id = {e["id"]: e for e in report["load"]}
    assert by_id["m1"]["assigned_points"] == 13
    assert by_id["m2"]["assigned_points"] == 3
    assert by_id["m1"]["type"] == "member"
    assert by_id["m1"]["name"] == "Lead Dev"
    # No member capacity is stored yet: capacity reads None (never 0/absent).
    assert by_id["m1"]["capacity"] is None
    assert by_id["m2"]["capacity"] is None


def test_load_counts_done_tasks_and_user_assignees(client):
    created = client.post(
        "/api/sprints", json={"name": "Goal Load 2", "startDate": "2026-12-21"}
    )
    assert created.status_code == 201
    sid = created.json()["id"]

    task = _make_task(client, "Done load", sid, 5, [{"type": "member", "id": "m1"}])
    assert task["id"]
    # Flip to done via full-payload PUT; done points still count as load.
    full = client.get("/api/tasks", params={"sprint": sid}).json()[0]
    payload = {
        "title": full["title"],
        "description": full.get("description", ""),
        "assignees": [{"type": a["type"], "id": a["id"]} for a in full["assignees"]],
        "dueDate": full["dueDate"],
        "status": "done",
        "priority": full["priority"],
        "sprint": sid,
        "points": full["points"],
        "tags": full.get("tags", []),
    }
    assert client.put(f"/api/tasks/{full['id']}", json=payload).status_code == 200

    # Login-user assignee (seed admin id 1): capacity is always None.
    _make_task(client, "User load", sid, 3, [{"type": "user", "id": 1}])

    report = _report(client, sid)
    assert report["committed_points"] == 8
    assert report["completed_points"] == 5
    by_key = {(e["type"], e["id"]): e for e in report["load"]}
    assert by_key[("member", "m1")]["assigned_points"] == 5
    assert by_key[("user", 1)]["assigned_points"] == 3
    assert by_key[("user", 1)]["capacity"] is None


def test_load_empty_sprint_zeros(client):
    created = client.post(
        "/api/sprints", json={"name": "Goal Load 3", "startDate": "2026-12-21"}
    )
    assert created.status_code == 201
    report = _report(client, created.json()["id"])
    assert report["committed_points"] == 0
    assert report["completed_points"] == 0
    assert report["load"] == []


def test_load_zero_capacity_edge_whitebox(tmp_path):
    """A stored member capacity of 0 is surfaced as 0 (never None, never a crash).

    No capacity column ships yet, so the report joins it defensively: this
    replays a future team_members.capacity column in a scratch DB and proves
    the zero edge flows through the real report path.
    """
    scratch = str(tmp_path / "capacity.db")
    db_lib.init_db(scratch)  # seeds samples (SPRINTFLOW_SEED_SAMPLES=1 in tests)
    conn = sqlite3.connect(scratch)
    try:
        conn.execute("ALTER TABLE team_members ADD COLUMN capacity INTEGER NULL")
        conn.execute("UPDATE team_members SET capacity = 0 WHERE id = 'm1'")
        conn.commit()
    finally:
        conn.close()

    report = db_lib.get_sprint_report("Sprint 14", db_path=scratch)
    assert report is not None
    by_id = {e["id"]: e for e in report["load"]}
    # Seed Sprint 14: m1 (Lead Dev) owns DEV-104 (5 pts) only.
    assert by_id["m1"]["assigned_points"] == 5
    assert by_id["m1"]["capacity"] == 0
    assert by_id["m1"]["capacity"] is not None
    # Members without a stored capacity still read None.
    assert by_id["m2"]["capacity"] is None


def test_legacy_db_without_goal_column_migrates(tmp_path):
    """Pre-goal DBs gain sprints.goal via the additive ALTER (init twice: idempotent)."""
    legacy = str(tmp_path / "pregoal.db")
    conn = sqlite3.connect(legacy)
    conn.execute(
        "CREATE TABLE team_members ("
        "id TEXT PRIMARY KEY, name TEXT NOT NULL, "
        "role TEXT NOT NULL DEFAULT 'Engineer', color TEXT NOT NULL DEFAULT 'bg-indigo-600')"
    )
    conn.execute(
        "CREATE TABLE sprints ("
        "id TEXT PRIMARY KEY, name TEXT NOT NULL, "
        "start_date TEXT NOT NULL, length_days INTEGER NOT NULL DEFAULT 14, "
        "status TEXT NOT NULL DEFAULT 'planned')"
    )
    conn.execute(
        "INSERT INTO sprints (id, name, start_date, length_days) VALUES "
        "('Old', 'Old', '2001-01-01', 14)"
    )
    conn.commit()
    conn.close()

    db_lib.init_db(legacy)
    db_lib.init_db(legacy)

    legacy_report = db_lib.get_sprint_report("Old", db_path=legacy)
    assert legacy_report is not None
    assert legacy_report["sprint"]["goal"] is None
    updated = db_lib.update_sprint("Old", goal="retro goal", goal_provided=True, db_path=legacy)
    assert updated is not None and updated["goal"] == "retro goal"
