"""Black-box HTTP tests for GET /api/stats/flow (cumulative flow diagram).

The endpoint derives per-day todo/inprogress/review/done stacks across a
sprint's working-day window from the task_activity status trail (no schema
changes): status per task per day = latest status entry on-or-before that
day, else the task's current status; tasks appear from their creation day.

Dated history is seeded the way test_sprints.py already does: tasks are
created over HTTP, then tasks.created_at + task_activity rows are backdated
through db.get_conn() (server timestamps would otherwise all be "today").
"""
import db as db_lib

FLOW_URL = "/api/stats/flow"


def _payload(title, sprint, **overrides):
    data = {
        "title": title,
        "description": "created by test_flow_stats",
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

    status_moves: [(created_at, old_value, new_value), ...]. Seeds AFTER the
    API calls so the HTTP-created rows keep today's stamp and only these
    rows land on the given days.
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
                "VALUES (?, 'Flow Test', 'flow@test.local', 'updated', "
                " 'status', ?, ?, ?)",
                (task_id, old, new, stamp),
            )


def _flow(client, qs=""):
    resp = client.get(f"{FLOW_URL}{qs}")
    assert resp.status_code == 200, resp.text
    return resp.json()


def _stacks(body):
    return [
        (d["date"], d["todo"], d["inprogress"], d["review"], d["done"])
        for d in body["days"]
    ]


# ---------- dated reconstruction (core TDD test) ----------


def test_flow_reconstructs_exact_stacks_from_dated_trail(client):
    sprint = _make_sprint(client, "CFD History", "2026-11-02", 5)
    sid = sprint["id"]

    task_a = _create(client, "Flow task A", sid)
    task_b = _create(client, "Flow task B", sid)
    task_c = _create(client, "Flow task C mid-sprint", sid)
    task_d = _create(client, "Flow task D no trail", sid)
    task_e = _create(client, "Flow task E after window", sid)

    # Final (current) statuses via the API — realistic trail tails, but all
    # stamped "today", i.e. after the 11-02..11-06 window, so the window days
    # only ever see the backdated rows below.
    for task_id, status in (
        (task_a["id"], "done"),
        (task_b["id"], "in_review"),
        (task_d["id"], "in_progress"),
        (task_e["id"], "done"),
    ):
        resp = client.patch(f"/api/tasks/{task_id}/status", json={"status": status})
        assert resp.status_code == 200, resp.text

    _backdate_task(
        task_a["id"],
        "2026-11-02 09:00:00",
        [
            ("2026-11-03 10:00:00", "todo", "in_progress"),
            ("2026-11-03 15:00:00", "in_progress", "in_review"),
            ("2026-11-05 10:00:00", "in_review", "done"),
        ],
    )
    _backdate_task(
        task_b["id"],
        "2026-11-02 09:00:00",
        [("2026-11-04 10:00:00", "todo", "in_review")],
    )
    # Mid-sprint creation, no trail: appears from 11-04 in current status.
    _backdate_task(task_c["id"], "2026-11-04 09:00:00")
    # No trail at all: current status (in_progress) on every day in-window.
    _backdate_task(task_d["id"], "2026-11-02 09:00:00")
    # Created after the window: never appears.
    _backdate_task(task_e["id"], "2026-11-09 09:00:00")

    body = _flow(client, f"?sprint={sid}")
    assert body["sprint"]["id"] == sid
    # Pre-first-entry days fall back to CURRENT status per the derivation
    # rule (A=done, B=in_review on 11-02); the 11-03 afternoon move wins the
    # same-day ordering; C joins 11-04; E is excluded throughout.
    assert _stacks(body) == [
        ("2026-11-02", 0, 1, 1, 1),
        ("2026-11-03", 0, 1, 2, 0),
        ("2026-11-04", 1, 1, 2, 0),
        ("2026-11-05", 1, 1, 1, 1),
        ("2026-11-06", 1, 1, 1, 1),
    ]
    assert all(
        set(d) == {"date", "todo", "inprogress", "review", "done"}
        for d in body["days"]
    )


# ---------- window / population rules ----------


def test_flow_window_is_working_days_only(client):
    # A 7-working-day sprint starting Monday spans 9 calendar days.
    sprint = _make_sprint(client, "CFD Weekends", "2026-11-02", 7)
    body = _flow(client, f"?sprint={sprint['id']}")
    assert [d["date"] for d in body["days"]] == [
        "2026-11-02",
        "2026-11-03",
        "2026-11-04",
        "2026-11-05",
        "2026-11-06",
        "2026-11-09",
        "2026-11-10",
    ]
    assert body["sprint"]["endDate"] == "2026-11-10"


def test_flow_backlog_status_counts_as_queued_todo(client):
    sprint = _make_sprint(client, "CFD Queued", "2026-11-02", 3)
    task = _create(client, "Flow backlog task", sprint["id"], status="backlog")
    _backdate_task(task["id"], "2026-11-02 09:00:00")
    assert _stacks(_flow(client, f"?sprint={sprint['id']}")) == [
        ("2026-11-02", 1, 0, 0, 0),
        ("2026-11-03", 1, 0, 0, 0),
        ("2026-11-04", 1, 0, 0, 0),
    ]


def test_flow_empty_sprint_returns_zero_stacks(client):
    sprint = _make_sprint(client, "CFD Empty", "2026-11-02", 3)
    body = _flow(client, f"?sprint={sprint['id']}")
    assert body["sprint"]["id"] == sprint["id"]
    assert _stacks(body) == [
        ("2026-11-02", 0, 0, 0, 0),
        ("2026-11-03", 0, 0, 0, 0),
        ("2026-11-04", 0, 0, 0, 0),
    ]


def test_flow_ignores_other_sprints_tasks(client):
    sprint = _make_sprint(client, "CFD Scoped", "2026-11-02", 2)
    task = _create(client, "Flow other-sprint task", "Sprint 14")
    _backdate_task(task["id"], "2026-11-02 09:00:00")
    assert _stacks(_flow(client, f"?sprint={sprint['id']}")) == [
        ("2026-11-02", 0, 0, 0, 0),
        ("2026-11-03", 0, 0, 0, 0),
    ]


# ---------- sprint resolution / auth ----------


def test_flow_defaults_to_active_sprint(client):
    sprints = client.get("/api/sprints").json()
    active = next(s for s in sprints if s["status"] == "active")
    body = _flow(client)
    assert body["sprint"]["id"] == active["id"]
    assert len(body["days"]) == active["lengthDays"]


def test_flow_unknown_sprint_404(client):
    resp = client.get(f"{FLOW_URL}?sprint=no-such-sprint")
    assert resp.status_code == 404


def test_flow_requires_auth(anon_client):
    resp = anon_client.get(FLOW_URL)
    assert resp.status_code == 401
