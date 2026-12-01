"""Black-box HTTP tests for dashboard history integrity (Batch 4).

D-M2: task create + full-PUT + any patch path that sets a sprint is a 400
  when the TARGET sprint is closed; moving OUT of a closed sprint stays
  allowed; failed writes mutate nothing.
D-M1: activation snapshots committed_points; report + velocity prefer the
  snapshot when set, else the live membership sum (legacy NULL fallback).
D-M3: sprint-move entries stamp the task's points at move time; movedOut /
  movedIn / carryover prefer the stamp, else live points (legacy fallback).
"""
import os
import sqlite3
from datetime import date, timedelta
from typing import Any, Dict


def _future(offset_days: int) -> str:
    return (date.today() + timedelta(days=offset_days)).isoformat()


def _create_sprint(client, name: str, offset_days: int) -> Dict[str, Any]:
    resp = client.post(
        "/api/sprints",
        json={"name": name, "startDate": _future(offset_days), "lengthDays": 5},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _task_payload(title, sprint, status, points):
    return {
        "title": title,
        "description": "",
        "assignees": [],
        "dueDate": _future(7),
        "status": status,
        "priority": "medium",
        "sprint": sprint,
        "points": points,
        "tags": [],
    }


def _create_task(client, sprint, status, points, title="History probe"):
    resp = client.post("/api/tasks", json=_task_payload(title, sprint, status, points))
    assert resp.status_code == 201, resp.text
    return resp.json()


def _full_put(client, task_id, **overrides):
    task = {t["id"]: t for t in client.get("/api/tasks").json()}[task_id]
    payload = {
        "title": task["title"],
        "description": task.get("description", ""),
        "assignees": [{"type": a["type"], "id": a["id"]} for a in task.get("assignees", [])],
        "dueDate": task["dueDate"],
        "status": task["status"],
        "priority": task["priority"],
        "sprint": task["sprint"],
        "points": task["points"],
        "tags": task.get("tags", []),
    }
    payload.update(overrides)
    return client.put(f"/api/tasks/{task_id}", json=payload)


def _report(client, sprint_id):
    resp = client.get(f"/api/sprints/{sprint_id}/report")
    assert resp.status_code == 200, resp.text
    return resp.json()


def _velocity_by_id(client, sprint_id):
    resp = client.get("/api/sprints/velocity")
    assert resp.status_code == 200, resp.text
    for entry in resp.json():
        if entry["id"] == sprint_id:
            return entry
    raise AssertionError(f"sprint {sprint_id!r} missing from velocity")


def _null_out_sprint_move_stamps():
    """Simulate legacy (pre-D-M3) trail entries: stamps back to NULL.

    stdlib sqlite3 against the test DB file only — no backend imports.
    """
    conn = sqlite3.connect(os.environ["SPRINTFLOW_DB_PATH"])
    try:
        conn.execute("UPDATE task_activity SET points = NULL WHERE field = 'sprint'")
        conn.commit()
    finally:
        conn.close()


# ---------- D-M2: closed-target guard ----------


def test_create_into_closed_sprint_400_and_creates_nothing(client):
    assert client.post("/api/sprints/Sprint 14/close", json={}).status_code == 200
    before = {t["id"] for t in client.get("/api/tasks").json()}

    resp = client.post(
        "/api/tasks", json=_task_payload("Nope", "Sprint 14", "todo", 3)
    )
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == "Cannot move task to closed sprint: Sprint 14"

    after = {t["id"] for t in client.get("/api/tasks").json()}
    assert after == before


def test_put_into_closed_sprint_400_and_mutates_nothing(client):
    assert client.post("/api/sprints/Sprint 15/close", json={}).status_code == 200
    before = {t["id"]: t for t in client.get("/api/tasks").json()}["DEV-106"]

    resp = _full_put(client, "DEV-106", sprint="Sprint 15")
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == "Cannot move task to closed sprint: Sprint 15"

    after = {t["id"]: t for t in client.get("/api/tasks").json()}["DEV-106"]
    assert after == before


def test_put_edit_inside_closed_sprint_stays_allowed(client):
    # Same-sprint edits are not moves: touching a task that already sits in
    # a closed sprint must not 400.
    assert client.post("/api/sprints/Sprint 14/close", json={}).status_code == 200
    resp = _full_put(client, "DEV-106", title="Edited inside closed")
    assert resp.status_code == 200, resp.text
    assert resp.json()["title"] == "Edited inside closed"


def test_move_out_of_closed_sprint_allowed(client):
    assert client.post("/api/sprints/Sprint 14/close", json={}).status_code == 200
    resp = _full_put(client, "DEV-106", sprint="Sprint 15")
    assert resp.status_code == 200, resp.text
    assert resp.json()["sprint"] == "Sprint 15"


def test_rollover_from_closed_sprint_escape_hatch_still_works(client):
    assert client.post("/api/sprints/Sprint 14/close", json={}).status_code == 200
    resp = client.post(
        "/api/sprints/Sprint 14/rollover", json={"target_sprint": "Sprint 15"}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["moved"] == 8


def test_patch_rank_into_closed_sprint_400(client):
    assert client.post("/api/sprints/Sprint 15/close", json={}).status_code == 200
    resp = client.patch(
        "/api/tasks/DEV-106/rank", json={"sprint": "Sprint 15", "status": "todo"}
    )
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == "Cannot move task to closed sprint: Sprint 15"


def test_promote_into_closed_latest_sprint_400(client):
    assert client.post("/api/sprints/Sprint 14/close", json={}).status_code == 200
    assert client.post("/api/sprints/Sprint 15/close", json={}).status_code == 200
    # DEV-115 is the seed Backlog task; latest sprint is now closed.
    resp = client.post("/api/tasks/DEV-115/promote")
    assert resp.status_code == 400, resp.text
    assert "Cannot move task to closed sprint" in resp.json()["detail"]


# ---------- D-M1: commitment snapshot ----------


def test_activation_snapshots_commitment_and_post_move_report_keeps_it(client):
    sid = _create_sprint(client, "Commit Snap", 30)["id"]
    five = _create_task(client, sid, "todo", 5, "Commit five")
    _create_task(client, sid, "todo", 3, "Commit three")

    assert client.post(f"/api/sprints/{sid}/activate").status_code == 200
    assert _report(client, sid)["committed_points"] == 8

    # Move the 5pt task out: snapshot holds, live totals shrink.
    assert _full_put(client, five["id"], sprint="Sprint 15").status_code == 200
    report = _report(client, sid)
    assert report["committed_points"] == 8
    assert report["totals"] == {"tasks": 1, "points": 3}
    assert _velocity_by_id(client, sid)["committed_points"] == 8


def test_legacy_null_snapshot_falls_back_to_live_sum(client):
    # Seed sprints were never activated post-migration: snapshot NULL, so
    # committed tracks the live membership sum exactly as before.
    report = _report(client, "Sprint 14")
    assert report["committed_points"] == 47
    assert report["committed_points"] == report["totals"]["points"]

    assert _full_put(client, "DEV-106", sprint="Sprint 15").status_code == 200
    report = _report(client, "Sprint 14")
    assert report["committed_points"] == 44
    assert report["committed_points"] == report["totals"]["points"]


# ---------- D-M3: points-in-trail ----------


def test_put_move_stamps_points_later_edit_keeps_moved_totals(client):
    assert _full_put(client, "DEV-106", sprint="Sprint 15").status_code == 200
    out_before = _report(client, "Sprint 14")["movedOut"]["points"]
    in_before = _report(client, "Sprint 15")["movedIn"]["points"]
    assert out_before == 3
    assert in_before == 3

    # Re-point the task's live points 3 -> 5; history must not follow.
    assert _full_put(client, "DEV-106", points=5).status_code == 200
    out_after = _report(client, "Sprint 14")
    in_after = _report(client, "Sprint 15")
    assert out_after["movedOut"]["points"] == 3
    assert in_after["movedIn"]["points"] == 3
    assert in_after["totals"]["points"] != out_before  # live side did change


def test_rollover_stamps_points_carryover_survives_later_edit(client):
    resp = client.post(
        "/api/sprints/Sprint 14/close", json={"rolloverTo": "Sprint 15"}
    )
    assert resp.status_code == 200, resp.text
    moved_before = _report(client, "Sprint 14")["movedOut"]["points"]
    carry_before = _velocity_by_id(client, "Sprint 14")["carryover_points"]
    assert moved_before == 36
    assert carry_before == 36

    # DEV-101 rode the rollover at 8pts; editing to 5 must not rewrite it.
    assert _full_put(client, "DEV-101", points=5).status_code == 200
    assert _report(client, "Sprint 14")["movedOut"]["points"] == 36
    assert _velocity_by_id(client, "Sprint 14")["carryover_points"] == 36


def test_legacy_null_stamp_falls_back_to_live_points(client):
    assert _full_put(client, "DEV-106", sprint="Sprint 15").status_code == 200
    assert _report(client, "Sprint 14")["movedOut"]["points"] == 3

    _null_out_sprint_move_stamps()  # entry is now legacy-shaped
    assert _report(client, "Sprint 14")["movedOut"]["points"] == 3  # live == 3

    assert _full_put(client, "DEV-106", points=5).status_code == 200
    assert _report(client, "Sprint 14")["movedOut"]["points"] == 5  # follows live
