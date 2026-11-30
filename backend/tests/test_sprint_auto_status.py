"""Black-box HTTP tests for date-driven sprint auto-status.

Every GET /api/sprints converges stored statuses against the calendar:
past sprints (end < today) become 'closed', and when no sprint is left
active the sprint whose window contains today is activated. Status flips
only — tasks are never moved and closed sprints are never resurrected.
Dates are computed relative to today so the suite stays green on any day.
"""
from datetime import date, timedelta


def _all_sprints(client):
    resp = client.get("/api/sprints")
    assert resp.status_code == 200
    return resp.json()


def _by_id(sprints):
    return {s["id"]: s for s in sprints}


def _make(client, name, start, length=5):
    resp = client.post(
        "/api/sprints",
        json={"name": name, "startDate": start.isoformat(), "lengthDays": length},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_past_active_sprint_auto_closes_on_list_read(client):
    old = _make(client, "Old Sprint", date.today() - timedelta(days=20))
    resp = client.post(f"/api/sprints/{old['id']}/activate")
    assert resp.status_code == 200
    assert resp.json()["status"] == "active"

    by_id = _by_id(_all_sprints(client))  # convergence happens on this read
    assert by_id[old["id"]]["status"] == "closed"
    actives = [s for s in by_id.values() if s["status"] == "active"]
    assert len(actives) == 1
    assert actives[0]["id"] != old["id"]


def test_current_window_sprint_auto_activates_when_no_active(client):
    for sid in ("Sprint 14", "Sprint 15"):
        resp = client.post(f"/api/sprints/{sid}/close", json={})
        assert resp.status_code == 200
    current = _make(client, "Current Sprint", date.today() - timedelta(days=1), 10)

    by_id = _by_id(_all_sprints(client))
    assert by_id[current["id"]]["status"] == "active"


def test_future_sprint_stays_planned(client):
    future = _make(client, "Future Sprint", date.today() + timedelta(days=10))

    by_id = _by_id(_all_sprints(client))
    assert by_id[future["id"]]["status"] == "planned"


def test_closed_sprint_never_resurrected_by_convergence(client):
    resp = client.post("/api/sprints/Sprint 14/close", json={})
    assert resp.status_code == 200

    by_id = _by_id(_all_sprints(client))
    assert by_id["Sprint 14"]["status"] == "closed"


def test_auto_close_moves_no_tasks(client):
    old = _make(client, "Task Home", date.today() - timedelta(days=20))
    client.post(f"/api/sprints/{old['id']}/activate")
    resp = client.post(
        "/api/tasks",
        json={
            "title": "Stays on the closed sprint",
            "dueDate": date.today().isoformat(),
            "sprint": old["id"],
        },
    )
    assert resp.status_code == 201, resp.text
    task_id = resp.json()["id"]

    by_id = _by_id(_all_sprints(client))  # triggers the auto-close
    assert by_id[old["id"]]["status"] == "closed"

    resp = client.get("/api/tasks", params={"sprint": old["id"]})
    assert resp.status_code == 200
    assert task_id in [t["id"] for t in resp.json()]
