"""Recurring tasks: cadence math, spawn, CRUD, RBAC.

The recurring router is mounted on a standalone test app (the parent wires
it into app.py separately), sharing the session tmp DB via SPRINTFLOW_DB_PATH.
"""
import sys
import os
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import recurring
from recurring import is_due_for_date

recurring_test_app = FastAPI()
recurring_test_app.include_router(recurring.router)


@pytest.fixture(scope="module")
def rclient(client):
    """Admin-authed client against the standalone recurring app."""
    with TestClient(recurring_test_app) as c:
        c.headers.update({"Authorization": client.headers["Authorization"]})
        yield c


@pytest.fixture(scope="module")
def role_tokens(client):
    """Login tokens for lead/member/viewer (created once; users survive reset)."""
    tokens = {}
    for role in ("lead", "member", "viewer"):
        email = f"recur-{role}@sprintflow.local"
        resp = client.post(
            "/api/auth/users",
            json={
                "email": email,
                "name": f"Recur {role}",
                "password": "Recur123!",
                "role": role,
            },
        )
        assert resp.status_code in (201, 400), resp.text  # 400 = already exists
        login = client.post(
            "/api/auth/login", json={"email": email, "password": "Recur123!"}
        )
        assert login.status_code == 200, login.text
        tokens[role] = login.json()["access_token"]
    return tokens


def _authed(token):
    c = TestClient(recurring_test_app)
    if token:
        c.headers.update({"Authorization": f"Bearer {token}"})
    return c


@pytest.fixture(autouse=True)
def _clean_templates(rclient):
    """POST /api/reset does not clear recurring_templates — wipe via API."""
    for t in rclient.get("/api/recurring").json():
        rclient.delete(f"/api/recurring/{t['id']}")
    yield
    for t in rclient.get("/api/recurring").json():
        rclient.delete(f"/api/recurring/{t['id']}")


def _payload(**overrides):
    body = {
        "title": "Weekly grooming",
        "description": "Refine the backlog",
        "points": 3,
        "priority": "medium",
        "assignees": [],
        "tags": ["Frontend"],
        "cadence": "weekly",
        "weekday": date.today().weekday(),
        "active": True,
    }
    body.update(overrides)
    return body


# ---------- cadence math (pure unit tests) ----------

def test_weekly_due_on_matching_weekday_only():
    monday = date(2026, 11, 30)  # a Monday
    assert monday.weekday() == 0
    assert is_due_for_date("weekly", 0, monday) is True
    assert is_due_for_date("weekly", 1, monday) is False
    assert is_due_for_date("weekly", 6, monday) is False


def test_biweekly_requires_even_iso_week():
    odd_monday = date(2026, 11, 30)  # ISO week 49 (odd)
    even_monday = date(2026, 12, 7)  # ISO week 50 (even)
    assert odd_monday.isocalendar()[1] % 2 == 1
    assert even_monday.isocalendar()[1] % 2 == 0
    assert is_due_for_date("biweekly", 0, odd_monday) is False
    assert is_due_for_date("biweekly", 0, even_monday) is True
    assert is_due_for_date("biweekly", 1, even_monday) is False


def test_monthly_exact_day_and_month_end_clamp():
    assert is_due_for_date("monthly", 15, date(2026, 3, 15)) is True
    assert is_due_for_date("monthly", 15, date(2026, 3, 14)) is False
    # 31st template clamps to the last day of shorter months.
    assert is_due_for_date("monthly", 31, date(2026, 1, 31)) is True
    assert is_due_for_date("monthly", 31, date(2026, 1, 30)) is False
    assert is_due_for_date("monthly", 31, date(2026, 2, 28)) is True  # non-leap Feb
    assert is_due_for_date("monthly", 31, date(2026, 2, 27)) is False
    assert is_due_for_date("monthly", 31, date(2024, 2, 29)) is True  # leap Feb
    assert is_due_for_date("monthly", 30, date(2026, 4, 30)) is True
    assert is_due_for_date("monthly", 30, date(2026, 4, 29)) is False
    assert is_due_for_date("monthly", 31, date(2026, 4, 30)) is True  # clamp, not 31st


def test_unknown_cadence_never_due():
    assert is_due_for_date("yearly", 0, date(2026, 11, 30)) is False


# ---------- CRUD ----------

def test_crud_roundtrip(rclient):
    created = rclient.post("/api/recurring", json=_payload()).json()
    assert created["id"] > 0
    assert created["title"] == "Weekly grooming"
    assert created["active"] is True
    assert created["lastSpawned"] is None
    assert created["tags"] == ["Frontend"]

    fetched = rclient.get(f"/api/recurring/{created['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["title"] == "Weekly grooming"

    updated = rclient.put(
        f"/api/recurring/{created['id']}",
        json=_payload(title="Weekly grooming v2", points=5, active=False),
    )
    assert updated.status_code == 200
    assert updated.json()["title"] == "Weekly grooming v2"
    assert updated.json()["points"] == 5
    assert updated.json()["active"] is False

    listed = rclient.get("/api/recurring").json()
    assert [t["id"] for t in listed] == [created["id"]]

    deleted = rclient.delete(f"/api/recurring/{created['id']}")
    assert deleted.status_code == 200
    assert rclient.get(f"/api/recurring/{created['id']}").status_code == 404


def test_crud_unknown_ids_404(rclient):
    assert rclient.get("/api/recurring/99999").status_code == 404
    assert rclient.put("/api/recurring/99999", json=_payload()).status_code == 404
    assert rclient.delete("/api/recurring/99999").status_code == 404


def test_create_validation(rclient):
    assert rclient.post("/api/recurring", json=_payload(cadence="yearly")).status_code == 422
    assert rclient.post("/api/recurring", json=_payload(title="   ")).status_code == 400
    assert rclient.post("/api/recurring", json=_payload(weekday=7)).status_code == 422
    assert rclient.post("/api/recurring", json=_payload(weekday=-1)).status_code == 422
    assert (
        rclient.post(
            "/api/recurring", json=_payload(cadence="monthly", weekday=0)
        ).status_code
        == 422
    )
    assert (
        rclient.post(
            "/api/recurring", json=_payload(cadence="monthly", weekday=32)
        ).status_code
        == 422
    )
    assert rclient.post("/api/recurring", json=_payload(priority="urgent")).status_code == 422
    assert rclient.post("/api/recurring", json=_payload(tags=["Nope"])).status_code == 400
    assert (
        rclient.post(
            "/api/recurring",
            json=_payload(assignees=[{"type": "member", "id": "ghost"}]),
        ).status_code
        == 400
    )
    # Monthly day-of-month is accepted.
    ok = rclient.post(
        "/api/recurring", json=_payload(cadence="monthly", weekday=31)
    )
    assert ok.status_code == 201


# ---------- spawn ----------

def test_spawn_creates_task_in_active_sprint(rclient, client):
    rclient.post("/api/recurring", json=_payload()).json()
    resp = rclient.post("/api/recurring/spawn")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["count"] == 1
    task = body["spawned"][0]
    assert task["title"] == "Weekly grooming"
    assert task["status"] == "todo"
    assert task["points"] == 3
    assert task["sprint"] == body["sprint"]
    # Sprint is the live active sprint, and the task is a real board task.
    active = [s for s in client.get("/api/sprints").json() if s["status"] == "active"]
    assert len(active) == 1
    assert body["sprint"] == active[0]["id"]
    tasks = client.get("/api/tasks", params={"sprint": body["sprint"]}).json()
    assert task["id"] in [t["id"] for t in tasks]
    # lastSpawned is stamped on the template.
    listed = rclient.get("/api/recurring").json()
    assert listed[0]["lastSpawned"] == date.today().isoformat()


def test_spawn_skips_already_spawned_today(rclient):
    rclient.post("/api/recurring", json=_payload())
    first = rclient.post("/api/recurring/spawn").json()
    assert first["count"] == 1
    second = rclient.post("/api/recurring/spawn").json()
    assert second["count"] == 0
    assert second["spawned"] == []


def test_spawn_skips_not_due_and_inactive(rclient):
    other_day = (date.today().weekday() + 1) % 7
    rclient.post("/api/recurring", json=_payload(title="Not due", weekday=other_day))
    rclient.post(
        "/api/recurring",
        json=_payload(title="Inactive", active=False),
    )
    body = rclient.post("/api/recurring/spawn").json()
    assert body["count"] == 0


def test_spawn_monthly_due_today(rclient):
    rclient.post(
        "/api/recurring",
        json=_payload(title="Month-end close", cadence="monthly", weekday=date.today().day),
    )
    body = rclient.post("/api/recurring/spawn").json()
    assert body["count"] == 1
    assert body["spawned"][0]["title"] == "Month-end close"


def test_spawn_no_active_sprint_404(rclient, client):
    rclient.post("/api/recurring", json=_payload())
    for sprint in client.get("/api/sprints").json():
        resp = client.post(f"/api/sprints/{sprint['id']}/close", json={})
        assert resp.status_code == 200, resp.text
    resp = rclient.post("/api/recurring/spawn")
    assert resp.status_code == 404


def test_get_auto_spawns_opportunistically(rclient, client):
    rclient.post("/api/recurring", json=_payload())
    before = {t["id"] for t in client.get("/api/tasks").json()}
    rclient.get("/api/recurring")  # read triggers the idempotent spawn pass
    after = client.get("/api/tasks").json()
    new_tasks = [t for t in after if t["id"] not in before]
    assert len(new_tasks) == 1
    assert new_tasks[0]["title"] == "Weekly grooming"
    # A second read spawns nothing more (idempotent).
    rclient.get("/api/recurring")
    again = client.get("/api/tasks").json()
    assert len([t for t in again if t["id"] not in before]) == 1


def test_get_without_active_sprint_still_lists(rclient, client):
    rclient.post("/api/recurring", json=_payload())
    for sprint in client.get("/api/sprints").json():
        client.post(f"/api/sprints/{sprint['id']}/close", json={})
    resp = rclient.get("/api/recurring")
    assert resp.status_code == 200  # auto-spawn failure never breaks the read
    assert len(resp.json()) == 1


def test_spawn_drops_stale_refs(rclient, client):
    created = rclient.post(
        "/api/recurring",
        json=_payload(assignees=[{"type": "member", "id": "m1"}], tags=["Frontend"]),
    ).json()
    assert created["assignees"] == [{"type": "member", "id": "m1"}]
    # Delete the member and tag AFTER the template was saved.
    client.delete("/api/team/m1")
    tag = next(t for t in client.get("/api/tags").json() if t["name"] == "Frontend")
    for t in client.get("/api/tasks").json():
        if "Frontend" in t.get("tags", []):
            client.put(f"/api/tasks/{t['id']}", json={
                "title": t["title"], "description": t["description"],
                "dueDate": t["dueDate"], "status": t["status"],
                "priority": t["priority"], "sprint": t["sprint"],
                "points": t["points"], "assignees": [], "tags": [],
            })
    assert client.delete(f"/api/tags/{tag['id']}").status_code == 200
    body = rclient.post("/api/recurring/spawn").json()
    assert body["count"] == 1
    assert body["spawned"][0]["assignees"] == []
    assert body["spawned"][0]["tags"] == []


# ---------- RBAC ----------

def test_read_open_to_all_roles(role_tokens):
    for role in ("lead", "member", "viewer"):
        c = _authed(role_tokens[role])
        assert c.get("/api/recurring").status_code == 200, role


def test_write_requires_lead_plus(role_tokens, rclient):
    created = rclient.post("/api/recurring", json=_payload()).json()
    for role in ("member", "viewer"):
        c = _authed(role_tokens[role])
        assert c.post("/api/recurring", json=_payload()).status_code == 403, role
        assert c.put(f"/api/recurring/{created['id']}", json=_payload()).status_code == 403, role
        assert c.delete(f"/api/recurring/{created['id']}").status_code == 403, role
        assert c.post("/api/recurring/spawn").status_code == 403, role
    lead = _authed(role_tokens["lead"])
    assert lead.post("/api/recurring", json=_payload(title="Lead template")).status_code == 201
    assert lead.put(f"/api/recurring/{created['id']}", json=_payload()).status_code == 200
    assert lead.post("/api/recurring/spawn").status_code == 200
    assert lead.delete(f"/api/recurring/{created['id']}").status_code == 200


def test_unauthenticated_is_401():
    anon = _authed(None)
    assert anon.get("/api/recurring").status_code == 401
    assert anon.post("/api/recurring", json=_payload()).status_code == 401
    assert anon.post("/api/recurring/spawn").status_code == 401
