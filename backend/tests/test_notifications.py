"""Black-box HTTP tests for GET /api/notifications.

The feed is derived read-only from the task_activity trail (plus the
sibling task_comments table when it exists): assigned + status events on
tasks currently touching the caller, newest-first, LIMIT 50.
"""
import uuid

NOTIF_USER_PASSWORD = "Notif123!"


def _unique_email(prefix="notif-user"):
    return f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"


def _payload(title="Notification test task", **overrides):
    data = {
        "title": title,
        "description": "created by test_notifications",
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


def _make_user(client, name="Notif User"):
    """Create a member login + return (user_id, auth headers)."""
    email = _unique_email()
    resp = client.post(
        "/api/auth/users",
        json={"email": email, "name": name, "password": NOTIF_USER_PASSWORD, "role": "member"},
    )
    assert resp.status_code in (200, 201), resp.text
    user_id = resp.json()["id"]
    login = client.post(
        "/api/auth/login", json={"email": email, "password": NOTIF_USER_PASSWORD}
    )
    assert login.status_code == 200, login.text
    return user_id, {"Authorization": f"Bearer {login.json()['access_token']}"}


def _assign_user(client, task, user_id):
    body = dict(_payload(), title=task["title"], description=task["description"])
    body["assignees"] = [{"type": "user", "id": user_id}]
    resp = client.put(f"/api/tasks/{task['id']}", json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _feed(client, headers, qs=""):
    resp = client.get(f"/api/notifications{qs}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _seed_user_events(client):
    """Assign one task to a fresh user + change its status; touch an
    unrelated member-owned task too. Returns (headers, task_id, feed)."""
    user_id, headers = _make_user(client)
    # Task 1: created unassigned, then assigned to the user, then moved.
    resp = client.post("/api/tasks", json=_payload(title="Watched task"))
    assert resp.status_code == 201, resp.text
    task = resp.json()
    _assign_user(client, task, user_id)
    resp = client.patch(f"/api/tasks/{task['id']}/status", json={"status": "in_progress"})
    assert resp.status_code == 200, resp.text
    # Task 2: unrelated (member-owned) with its own status change.
    member_id = client.get("/api/team").json()[0]["id"]
    resp = client.post(
        "/api/tasks",
        json=_payload(
            title="Unrelated task",
            assignees=[{"type": "member", "id": member_id}],
        ),
    )
    assert resp.status_code == 201, resp.text
    other = resp.json()
    resp = client.patch(f"/api/tasks/{other['id']}/status", json={"status": "done"})
    assert resp.status_code == 200, resp.text
    return headers, task["id"], _feed(client, headers)


def test_feed_contains_exactly_user_events_newest_first(client):
    headers, task_id, feed = _seed_user_events(client)
    # Exactly the assign + the status change; the unrelated task's trail
    # (and 'created' entries) never surface.
    assert [i["kind"] for i in feed] == ["status", "assigned"]
    assert all(i["task_id"] == task_id for i in feed)
    for item in feed:
        assert {"id", "task_id", "kind", "text", "created_at"} <= set(item)
        assert item["text"] and item["created_at"]
    assert feed[0]["created_at"] >= feed[1]["created_at"]


def test_since_filters_feed(client):
    _headers, _task_id, feed = _seed_user_events(client)
    headers = _headers
    assert len(feed) == 2
    newest, oldest = feed[0], feed[1]
    # Distant past (ISO with T + Z accepted) returns everything.
    assert len(_feed(client, headers, "?since=2000-01-01T00:00:00Z")) == 2
    # Distant future returns nothing.
    assert _feed(client, headers, "?since=2999-01-01T00:00:00") == []
    # since == newest stamp excludes newest (strictly-newer semantics).
    rest = _feed(client, headers, f"?since={newest['created_at']}")
    assert all(i["created_at"] > newest["created_at"] for i in rest)
    assert newest["id"] not in [i["id"] for i in rest]
    # Garbage since degrades to unfiltered, never 422.
    assert len(_feed(client, headers, "?since=not-a-date")) == 2
    assert oldest["id"]  # oldest item is well-formed


def test_notifications_require_auth(anon_client):
    resp = anon_client.get("/api/notifications")
    assert resp.status_code == 401


def test_user_with_no_tasks_gets_empty_feed(client):
    _user_id, headers = _make_user(client, name="No Tasks User")
    assert _feed(client, headers) == []


def test_kinds_limited_to_known_set(client):
    headers, _task_id, feed = _seed_user_events(client)
    assert feed
    assert {i["kind"] for i in feed} <= {"assigned", "status", "commented"}
    # Feed still works when the sibling task_comments table is absent.
    assert len(_feed(client, headers, "?since=2000-01-01")) == len(feed)
