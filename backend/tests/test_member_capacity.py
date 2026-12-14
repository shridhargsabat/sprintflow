"""Black-box HTTP tests for per-member capacity (D-M9).

Backend contract:
- team_members.capacity_points INTEGER NULL (additive, PRAGMA-guarded ALTER).
- POST/PUT /api/team accept optional capacity_points (strict integer >= 0,
  422 otherwise); PUT-as-PATCH (omitted keeps, explicit null clears).
- GET /api/team echoes capacity_points (null when unset).
- Report load[].capacity returns the stored value (null when unset, 0 stays
  0); report/velocity math is otherwise unchanged.
- Legacy DB files without the column migrate with rows intact and
  report/load outputs identical to pre-migration.
"""
import sqlite3

import pytest

import db as db_lib
import sprint_calendar


def _team_by_id(client):
    resp = client.get("/api/team")
    assert resp.status_code == 200
    return {m["id"]: m for m in resp.json()}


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


# ---------- unset / null (fallback path) ----------


def test_default_capacity_unset_null_everywhere(client):
    members = client.get("/api/team").json()
    assert members, "seed team must be non-empty"
    for m in members:
        assert "capacity_points" in m, f"member missing capacity_points: {m}"
        assert m["capacity_points"] is None

    report = _report(client, "Sprint 14")
    assert report["load"], "seed sprint must have load entries"
    for entry in report["load"]:
        if entry["type"] == "member":
            assert entry["capacity"] is None


def test_post_without_capacity_stores_null(client):
    resp = client.post("/api/team", json={"name": "No Cap", "role": "Dev"})
    assert resp.status_code == 201
    assert resp.json()["capacity_points"] is None
    assert _team_by_id(client)[resp.json()["id"]]["capacity_points"] is None


# ---------- set capacity -> load returns it ----------


def test_set_capacity_post_and_load_returns_it(client):
    created = client.post(
        "/api/team", json={"name": "Cap Set", "capacity_points": 21}
    )
    assert created.status_code == 201
    member_id = created.json()["id"]
    assert created.json()["capacity_points"] == 21
    assert _team_by_id(client)[member_id]["capacity_points"] == 21

    made = client.post(
        "/api/sprints", json={"name": "Cap Load 1", "startDate": sprint_calendar.future_start()}
    )
    assert made.status_code == 201
    sid = made.json()["id"]
    _make_task(client, "Cap task", sid, 5, [{"type": "member", "id": member_id}])

    report = _report(client, sid)
    by_id = {e["id"]: e for e in report["load"]}
    assert by_id[member_id]["assigned_points"] == 5
    assert by_id[member_id]["capacity"] == 21


def test_capacity_zero_surfaced_as_zero_not_null(client):
    created = client.post(
        "/api/team", json={"name": "Zero Cap", "capacity_points": 0}
    )
    assert created.status_code == 201
    assert created.json()["capacity_points"] == 0

    made = client.post(
        "/api/sprints", json={"name": "Cap Load 0", "startDate": sprint_calendar.future_start()}
    )
    assert made.status_code == 201
    sid = made.json()["id"]
    _make_task(
        client, "Zero task", sid, 3, [{"type": "member", "id": created.json()["id"]}]
    )
    by_id = {e["id"]: e for e in _report(client, sid)["load"]}
    assert by_id[created.json()["id"]]["capacity"] == 0
    assert by_id[created.json()["id"]]["capacity"] is not None


def test_report_velocity_math_unchanged_by_capacity(client):
    before = _report(client, "Sprint 14")
    committed, completed = before["committed_points"], before["completed_points"]
    vel_before = client.get("/api/sprints/velocity").json()

    member_id = next(iter(_team_by_id(client)))
    resp = client.put(
        f"/api/team/{member_id}",
        json={"name": _team_by_id(client)[member_id]["name"], "capacity_points": 34},
    )
    assert resp.status_code == 200

    after = _report(client, "Sprint 14")
    assert after["committed_points"] == committed
    assert after["completed_points"] == completed
    assert after["totals"] == before["totals"]
    assert after["completed"]["points"] == before["completed"]["points"]
    assert client.get("/api/sprints/velocity").json() == vel_before


# ---------- PUT-as-PATCH: set / omit-keeps / explicit-null-clears ----------


def test_put_capacity_patch_semantics(client):
    created = client.post("/api/team", json={"name": "Patch Cap"}).json()
    mid = created["id"]
    assert created["capacity_points"] is None

    resp = client.put(f"/api/team/{mid}", json={"name": "Patch Cap", "capacity_points": 13})
    assert resp.status_code == 200
    assert resp.json()["capacity_points"] == 13

    # Omitted keeps the stored value (and preserves other fields).
    resp = client.put(f"/api/team/{mid}", json={"name": "Patch Cap Renamed"})
    assert resp.status_code == 200
    assert resp.json()["capacity_points"] == 13
    assert resp.json()["name"] == "Patch Cap Renamed"

    # Explicit null clears to NULL.
    resp = client.put(
        f"/api/team/{mid}", json={"name": "Patch Cap Renamed", "capacity_points": None}
    )
    assert resp.status_code == 200
    assert resp.json()["capacity_points"] is None
    assert _team_by_id(client)[mid]["capacity_points"] is None


# ---------- invalid -> 422 ----------


@pytest.mark.parametrize("bad", [-1, -100, "abc", "10", 2.5, True, False, [5], {"v": 5}, 10000, 10**30])
def test_post_capacity_invalid_422(client, bad):
    resp = client.post("/api/team", json={"name": "Bad Cap", "capacity_points": bad})
    assert resp.status_code == 422, f"{bad!r} -> {resp.status_code}: {resp.text}"


def test_post_capacity_boundary_9999_accepted(client):
    resp = client.post(
        "/api/team", json={"name": "Max Cap", "capacity_points": 9999}
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["capacity_points"] == 9999


@pytest.mark.parametrize("bad", [-1, "abc", "10", 2.5, True, 10000])
def test_put_capacity_invalid_422_and_stored_untouched(client, bad):
    created = client.post(
        "/api/team", json={"name": "Keep Cap", "capacity_points": 8}
    ).json()
    resp = client.put(
        f"/api/team/{created['id']}", json={"name": "Keep Cap", "capacity_points": bad}
    )
    assert resp.status_code == 422, f"{bad!r} -> {resp.status_code}: {resp.text}"
    assert _team_by_id(client)[created["id"]]["capacity_points"] == 8


# ---------- legacy migration ----------


def test_legacy_db_without_capacity_column_migrates(tmp_path):
    """Pre-capacity files gain the column via additive ALTER (init twice).

    Rows stay intact and report/load/team outputs are byte-identical to
    pre-migration (NULL-safe reads on the legacy shape).
    """
    scratch = str(tmp_path / "precap.db")
    db_lib.init_db(scratch)  # full schema + samples (SPRINTFLOW_SEED_SAMPLES=1)
    conn = sqlite3.connect(scratch)
    try:
        conn.execute("ALTER TABLE team_members DROP COLUMN capacity_points")
        conn.commit()
        cols = [r[1] for r in conn.execute("PRAGMA table_info(team_members)").fetchall()]
        assert "capacity_points" not in cols
    finally:
        conn.close()

    # Pre-migration reads on the legacy shape (NULL-safe, never 500).
    pre_report = db_lib.get_sprint_report("Sprint 14", db_path=scratch)
    assert pre_report is not None
    pre_team = db_lib.list_team(db_path=scratch)
    assert pre_team
    assert all(m["capacity_points"] is None for m in pre_team)
    assert all(
        e["capacity"] is None for e in pre_report["load"] if e["type"] == "member"
    )
    pre_ids = [m["id"] for m in pre_team]

    db_lib.init_db(scratch)
    db_lib.init_db(scratch)  # idempotent

    conn = sqlite3.connect(scratch)
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(team_members)").fetchall()]
        assert "capacity_points" in cols
    finally:
        conn.close()

    post_team = db_lib.list_team(db_path=scratch)
    post_report = db_lib.get_sprint_report("Sprint 14", db_path=scratch)
    assert [m["id"] for m in post_team] == pre_ids  # rows intact, order kept
    assert post_team == pre_team  # outputs identical to pre-migration
    assert post_report == pre_report
