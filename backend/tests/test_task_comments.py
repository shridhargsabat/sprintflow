"""Black-box HTTP tests for task comments: GET/POST /api/tasks/{id}/comments.

Covers the post+list round-trip, 404 on unknown tasks, 400 on blank
bodies, 422 on over-long bodies, 403 for viewers posting, and the
'commented' entry in the task_activity trail.
"""

VIEWER_EMAIL = "commentsviewer@sprintflow.local"
VIEWER_PASSWORD = "Commentsviewer123!"
MEMBER_EMAIL = "commentsmember@sprintflow.local"
MEMBER_PASSWORD = "Commentsmember123!"
MAX_BODY = 2000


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


def _viewer_headers(client):
    _ensure_user(client, VIEWER_EMAIL, "Comments Viewer", VIEWER_PASSWORD, "viewer")
    return _headers_for(client, VIEWER_EMAIL, VIEWER_PASSWORD)


def _member_headers(client):
    _ensure_user(client, MEMBER_EMAIL, "Comments Member", MEMBER_PASSWORD, "member")
    return _headers_for(client, MEMBER_EMAIL, MEMBER_PASSWORD)


def _task_payload(**overrides):
    data = {
        "title": "Comment probe",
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


def _create_task(client):
    resp = client.post("/api/tasks", json=_task_payload())
    assert resp.status_code == 201, resp.text
    return resp.json()


def _trail(client, task_id):
    resp = client.get(f"/api/tasks/{task_id}/activity")
    assert resp.status_code == 200, resp.text
    return resp.json()


# ---------- round-trip ----------

def test_post_and_list_round_trip(client):
    task = _create_task(client)
    post = client.post(
        f"/api/tasks/{task['id']}/comments", json={"body": "First comment"}
    )
    assert post.status_code == 201, post.text
    created = post.json()
    assert created["taskId"] == task["id"]
    assert created["body"] == "First comment"
    assert created["author"] == "Admin"
    assert created["id"]
    assert created["createdAt"]

    second = client.post(
        f"/api/tasks/{task['id']}/comments", json={"body": "Second comment"}
    )
    assert second.status_code == 201, second.text

    got = client.get(f"/api/tasks/{task['id']}/comments")
    assert got.status_code == 200, got.text
    comments = got.json()
    assert [c["body"] for c in comments] == ["First comment", "Second comment"]


def test_comments_isolated_per_task(client):
    first = _create_task(client)
    second = _create_task(client)
    resp = client.post(
        f"/api/tasks/{first['id']}/comments", json={"body": "Only on first"}
    )
    assert resp.status_code == 201, resp.text
    assert [c["body"] for c in client.get(f"/api/tasks/{first['id']}/comments").json()] == [
        "Only on first"
    ]
    assert client.get(f"/api/tasks/{second['id']}/comments").json() == []


def test_list_empty_for_fresh_task(client):
    task = _create_task(client)
    resp = client.get(f"/api/tasks/{task['id']}/comments")
    assert resp.status_code == 200, resp.text
    assert resp.json() == []


# ---------- 404 / auth ----------

def test_get_unknown_task_404(client):
    resp = client.get("/api/tasks/DEV-999999/comments")
    assert resp.status_code == 404


def test_post_unknown_task_404(client):
    resp = client.post("/api/tasks/DEV-999999/comments", json={"body": "Ghost"})
    assert resp.status_code == 404


def test_comments_require_auth(anon_client):
    assert anon_client.get("/api/tasks/DEV-101/comments").status_code == 401
    assert (
        anon_client.post("/api/tasks/DEV-101/comments", json={"body": "Hi"}).status_code
        == 401
    )


def test_viewer_can_list_but_not_post(client):
    task = _create_task(client)
    headers = _viewer_headers(client)
    resp = client.get(f"/api/tasks/{task['id']}/comments", headers=headers)
    assert resp.status_code == 200, resp.text
    denied = client.post(
        f"/api/tasks/{task['id']}/comments", json={"body": "Viewer try"}, headers=headers
    )
    assert denied.status_code == 403


def test_member_can_post(client):
    task = _create_task(client)
    headers = _member_headers(client)
    resp = client.post(
        f"/api/tasks/{task['id']}/comments", json={"body": "Member note"}, headers=headers
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["author"] == "Comments Member"


# ---------- validation ----------

def test_post_blank_body_400(client):
    task = _create_task(client)
    for blank in ("", "   "):
        resp = client.post(
            f"/api/tasks/{task['id']}/comments", json={"body": blank}
        )
        assert resp.status_code == 400, resp.text


def test_post_overlong_body_422(client):
    task = _create_task(client)
    resp = client.post(
        f"/api/tasks/{task['id']}/comments", json={"body": "x" * (MAX_BODY + 1)}
    )
    assert resp.status_code == 422, resp.text


def test_post_max_length_body_ok(client):
    task = _create_task(client)
    resp = client.post(
        f"/api/tasks/{task['id']}/comments", json={"body": "y" * MAX_BODY}
    )
    assert resp.status_code == 201, resp.text


# ---------- activity trail ----------

def test_comment_logs_commented_activity(client):
    task = _create_task(client)
    resp = client.post(
        f"/api/tasks/{task['id']}/comments", json={"body": "Trail check"}
    )
    assert resp.status_code == 201, resp.text
    trail = _trail(client, task["id"])
    assert trail, "comment must leave a trail entry"
    latest = trail[0]
    assert latest["action"] == "commented"
    assert latest["taskId"] == task["id"]
    assert latest["actor"] == "Admin"
