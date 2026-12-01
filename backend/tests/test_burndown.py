"""Tests for GET /api/sprints/{id}/burndown (backend/burndown.py, Batch 2).

The endpoint derives daily remaining points from the task_activity status
trail (latest new_value on-or-before day d, creation-day gating, current
status fallback) with a linear committed->0 ideal, null remaining for
future days, and a ±10% verdict band at todayIndex.

NOTE on style: conftest is black-box over the main app, but burndown.py
owns its APIRouter and the parent wires it into app.py separately — so
these tests mount burndown.router on a test-local FastAPI app sharing the
same process, JWT secret, and tmp DB. Auth (admin/viewer/anon) exercises
the real auth dependency; dated history is seeded the way
test_flow_stats.py does (HTTP creates + created_at/activity backdate
through db.get_conn(), since server stamps would otherwise all land on
"today").
"""
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import burndown as burndown_lib
import db as db_lib

_mini_app = FastAPI()
_mini_app.include_router(burndown_lib.router)


@pytest.fixture()
def bclient(client):
    """Authed mini-app client (same admin token + tmp DB as `client`)."""
    with TestClient(_mini_app) as c:
        auth = client.headers.get("Authorization")
        if auth:
            c.headers.update({"Authorization": auth})
        yield c


@pytest.fixture()
def anon_bclient():
    with TestClient(_mini_app) as c:
        yield c


def _payload(title, sprint, **overrides):
    data = {
        "title": title,
        "description": "created by test_burndown",
        "assignees": [],
        "dueDate": "2026-12-05",
        "status": "todo",
        "priority": "medium",
        "sprint": sprint,
        "points": 3,
        "tags": ["QA"],
    }
    data.update(overrides)
    return data


def _create(client, title, sprint, **overrides):
    resp = client.post("/api/tasks", json=_payload(title, sprint, **overrides))
    assert resp.status_code == 201, resp.text
    return resp.json()


def _make_sprint(client, name, start_date, length_days):
    resp = client.post(
        "/api/sprints",
        json={"name": name, "startDate": start_date, "lengthDays": length_days},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _backdate_task(task_id, created_at, status_moves=()):
    """Pin created_at + append dated status-trail rows (ascending day order).

    Seeds AFTER the API calls so the HTTP-created rows keep today's stamp
    and only these rows land on the given days.
    """
    with db_lib.get_conn() as conn:
        conn.execute(
            "UPDATE tasks SET created_at = ? WHERE id = ?", (created_at, task_id)
        )
        for stamp, old, new in status_moves:
            conn.execute(
                "INSERT INTO task_activity "
                "(task_id, actor_name, actor_email, action, field, "
                " old_value, new_value, created_at) "
                "VALUES (?, 'Burndown Test', 'burndown@test.local', 'updated', "
                " 'status', ?, ?, ?)",
                (task_id, old, new, stamp),
            )


def _burndown(bclient, sprint_ref):
    resp = bclient.get(f"/api/sprints/{sprint_ref}/burndown")
    assert resp.status_code == 200, resp.text
    return resp.json()


# ---------- dated reconstruction (core test) ----------


def test_burndown_reconstructs_remaining_from_dated_trail(client, bclient):
    sprint = _make_sprint(client, "Burndown History", "2026-11-02", 5)
    sid = sprint["id"]

    task_a = _create(client, "Burndown task A", sid, points=5)
    task_b = _create(client, "Burndown task B", sid, points=3)
    task_c = _create(client, "Burndown task C mid-sprint", sid, points=2)

    # Final (current) statuses via the API — realistic trail tails, but all
    # stamped "today" (after the 11-02..11-06 window), so the window days
    # only ever see the backdated rows below.
    resp = client.patch(f"/api/tasks/{task_a['id']}/status", json={"status": "done"})
    assert resp.status_code == 200, resp.text
    resp = client.patch(
        f"/api/tasks/{task_c['id']}/status", json={"status": "in_progress"}
    )
    assert resp.status_code == 200, resp.text

    _backdate_task(
        task_a["id"],
        "2026-11-02 09:00:00",
        [
            ("2026-11-02 10:00:00", "todo", "in_progress"),
            ("2026-11-04 10:00:00", "in_progress", "done"),
        ],
    )
    # No trail at all: current status (todo) on every day in-window.
    _backdate_task(task_b["id"], "2026-11-02 09:00:00")
    # Mid-sprint creation, no trail: appears from 11-04 in current status.
    _backdate_task(task_c["id"], "2026-11-04 09:00:00")

    body = _burndown(bclient, sid)
    assert body["sprint"]["id"] == sid
    assert [(d["date"], d["remaining"]) for d in body["days"]] == [
        ("2026-11-02", 8),  # A 5 (in_progress) + B 3
        ("2026-11-03", 8),  # A still open + B 3
        ("2026-11-04", 5),  # A done; B 3 + C 2 (joins today)
        ("2026-11-05", 5),
        ("2026-11-06", 5),
    ]
    assert body["committedPoints"] == 10
    assert body["completedPoints"] == 5
    # Fixed past window: today is past the end, so the verdict sits on the
    # last day — 5 pts left against a 0 ideal reads behind.
    assert body["todayIndex"] == 4
    assert body["onTrack"] is False
    assert "day 5 of 5" in body["verdictReason"]
    assert all(
        set(d) == {"date", "remaining", "ideal"} for d in body["days"]
    )


def test_burndown_ideal_is_linear_committed_to_zero(client, bclient):
    sprint = _make_sprint(client, "Burndown Ideal", "2026-11-02", 5)
    _create(client, "Burndown ideal task", sprint["id"], points=8)
    body = _burndown(bclient, sprint["id"])
    ideals = [d["ideal"] for d in body["days"]]
    assert ideals == pytest.approx([8.0, 6.0, 4.0, 2.0, 0.0])
    assert ideals[0] == body["committedPoints"]
    assert ideals[-1] == 0


# ---------- future clipping / verdict gating ----------


def test_burndown_future_days_are_null_and_verdict_is_at_today(client, bclient):
    # Window straddling today: 30 working days from two weeks ago, so today
    # is strictly inside regardless of weekday.
    start = (date.today() - timedelta(days=14)).isoformat()
    sprint = _make_sprint(client, "Burndown Straddle", start, 30)
    task = _create(client, "Burndown straddle task", sprint["id"], points=5)
    _backdate_task(task["id"], f"{start} 09:00:00")

    body = _burndown(bclient, sprint["id"])
    today_iso = date.today().isoformat()
    past = [d for d in body["days"] if d["date"] <= today_iso]
    future = [d for d in body["days"] if d["date"] > today_iso]
    assert past and future, "window must straddle today"
    assert all(d["remaining"] is None for d in future)
    assert all(isinstance(d["remaining"], int) for d in past)
    # Ideal still spans the whole window (committed -> 0).
    assert body["days"][0]["ideal"] == body["committedPoints"]
    assert body["days"][-1]["ideal"] == 0
    assert body["todayIndex"] == len(past) - 1
    # 5 pts still open ~10 working days into a 30-day window sits above the
    # 10% band (5 > ideal*1.1 for every reachable todayIndex >= 7).
    assert body["onTrack"] is False
    assert body["verdictReason"]


def test_burndown_on_track_when_finished(client, bclient):
    sprint = _make_sprint(client, "Burndown Finished", "2026-11-02", 3)
    task = _create(client, "Burndown finished task", sprint["id"], points=5)
    resp = client.patch(f"/api/tasks/{task['id']}/status", json={"status": "done"})
    assert resp.status_code == 200, resp.text
    _backdate_task(
        task["id"],
        "2026-11-02 09:00:00",
        [("2026-11-03 10:00:00", "todo", "done")],
    )

    body = _burndown(bclient, sprint["id"])
    # Pre-first-entry days show the CURRENT status (done), so the series
    # reads 0 throughout — the documented no-trail approximation.
    assert [d["remaining"] for d in body["days"]] == [0, 0, 0]
    assert body["completedPoints"] == 5
    assert body["todayIndex"] == 2
    assert body["onTrack"] is True
    assert "within 10% band" in body["verdictReason"]


def test_burndown_before_start_has_no_verdict(client, bclient):
    start = (date.today() + timedelta(days=30)).isoformat()
    sprint = _make_sprint(client, "Burndown Future", start, 5)
    _create(client, "Burndown future task", sprint["id"], points=5)

    body = _burndown(bclient, sprint["id"])
    assert body["committedPoints"] == 5
    assert all(d["remaining"] is None for d in body["days"])
    assert body["todayIndex"] == -1
    assert body["onTrack"] is None
    assert body["verdictReason"] == "Sprint has not started"


def test_burndown_empty_sprint_has_no_verdict(client, bclient):
    sprint = _make_sprint(client, "Burndown Empty", "2026-11-02", 3)
    body = _burndown(bclient, sprint["id"])
    assert body["committedPoints"] == 0
    assert body["completedPoints"] == 0
    # Past days still report numeric (zero) remaining — only FUTURE days
    # are null; the missing verdict comes from the empty commitment.
    assert [(d["date"], d["remaining"]) for d in body["days"]] == [
        ("2026-11-02", 0),
        ("2026-11-03", 0),
        ("2026-11-04", 0),
    ]
    assert body["todayIndex"] == 2
    assert body["onTrack"] is None
    assert body["verdictReason"] == "No story points committed"


# ---------- scope / population rules ----------


def test_burndown_ignores_other_sprints_and_post_window_tasks(client, bclient):
    sprint = _make_sprint(client, "Burndown Scoped", "2026-11-02", 2)
    other = _create(client, "Burndown other-sprint task", "Sprint 14", points=13)
    _backdate_task(other["id"], "2026-11-02 09:00:00")
    late = _create(client, "Burndown post-window task", sprint["id"], points=8)
    _backdate_task(late["id"], "2026-11-09 09:00:00")

    body = _burndown(bclient, sprint["id"])
    assert [(d["date"], d["remaining"]) for d in body["days"]] == [
        ("2026-11-02", 0),
        ("2026-11-03", 0),
    ]
    # committedPoints is LIVE membership (documented D-M1 approximation):
    # the post-window task counts toward the denominator even though it
    # never appears in any day's remaining.
    assert body["committedPoints"] == 8
    assert body["days"][0]["ideal"] == 8


def test_burndown_resolves_sprint_by_name(client, bclient):
    sprint = _make_sprint(client, "Burndown By Name", "2026-11-02", 2)
    body = _burndown(bclient, "Burndown By Name")
    assert body["sprint"]["id"] == sprint["id"]


# ---------- errors / auth ----------


def test_burndown_unknown_sprint_404(bclient):
    resp = bclient.get("/api/sprints/no-such-sprint/burndown")
    assert resp.status_code == 404


def test_burndown_requires_auth(anon_bclient):
    resp = anon_bclient.get("/api/sprints/anything/burndown")
    assert resp.status_code == 401


def test_burndown_readable_by_viewer_role(client, bclient):
    created = client.post(
        "/api/auth/users",
        json={
            "email": "burndown-viewer@example.com",
            "name": "Burndown Viewer",
            "password": "Viewer123!",
            "role": "viewer",
        },
    )
    assert created.status_code == 201, created.text
    login = client.post(
        "/api/auth/login",
        json={"email": "burndown-viewer@example.com", "password": "Viewer123!"},
    )
    assert login.status_code == 200, login.text
    sprint = _make_sprint(client, "Burndown Viewer", "2026-11-02", 2)

    old = bclient.headers.get("Authorization")
    try:
        bclient.headers.update(
            {"Authorization": f"Bearer {login.json()['access_token']}"}
        )
        body = _burndown(bclient, sprint["id"])
        assert body["sprint"]["id"] == sprint["id"]
        assert set(body) == {
            "sprint",
            "days",
            "committedPoints",
            "completedPoints",
            "todayIndex",
            "onTrack",
            "verdictReason",
        }
    finally:
        if old is not None:
            bclient.headers.update({"Authorization": old})
