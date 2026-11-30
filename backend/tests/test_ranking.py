"""Black-box HTTP tests for manual task ranking (drag-to-reorder).

Contract:
- tasks.rank is additive (REAL NULL); new tasks get per-bucket max(rank)+1.
- PATCH /api/tasks/{id}/rank takes before_id/after_id (tasks.edit),
  computing a fractional rank between the neighbors (both null = end).
- Unknown task/neighbor ids are 404; rank is per sprint-plus-status bucket
  and moving across buckets re-ranks into the target bucket end.
- GET /api/tasks orders by rank NULLS LAST, then rowid.
"""
import uuid


def _payload(title="Rank probe", **overrides):
    data = {
        "title": title,
        "description": "ranking probe",
        "assignees": [],
        "dueDate": "2026-12-05",
        "status": "todo",
        "priority": "medium",
        "sprint": f"Rank {uuid.uuid4().hex[:8]}",
        "points": 3,
        "tags": ["QA"],
    }
    data.update(overrides)
    return data


def _make(client, **overrides):
    resp = client.post("/api/tasks", json=_payload(**overrides))
    assert resp.status_code == 201, resp.text
    return resp.json()


def _bucket_ids(client, sprint, status="todo"):
    resp = client.get(
        "/api/tasks", params={"sprint": sprint, "status": status, "limit": 1000}
    )
    assert resp.status_code == 200
    return [t["id"] for t in resp.json()]


def _ranks(client, sprint, status="todo"):
    resp = client.get(
        "/api/tasks", params={"sprint": sprint, "status": status, "limit": 1000}
    )
    assert resp.status_code == 200
    return {t["id"]: t["rank"] for t in resp.json()}


# ---------- new-task ranks ----------

def test_new_tasks_get_sequential_ranks_in_bucket(client):
    sprint = f"Rank {uuid.uuid4().hex[:8]}"
    a = _make(client, title="rank-a", sprint=sprint)
    b = _make(client, title="rank-b", sprint=sprint)
    c = _make(client, title="rank-c", sprint=sprint)
    assert a["rank"] == 1.0
    assert b["rank"] == 2.0
    assert c["rank"] == 3.0
    assert _bucket_ids(client, sprint) == [a["id"], b["id"], c["id"]]


def test_new_task_rank_is_per_bucket(client):
    sprint = f"Rank {uuid.uuid4().hex[:8]}"
    first_todo = _make(client, title="t1", sprint=sprint, status="todo")
    first_done = _make(client, title="d1", sprint=sprint, status="done")
    assert first_todo["rank"] == 1.0
    assert first_done["rank"] == 1.0


# ---------- reorder within bucket ----------

def test_reorder_middle_to_top(client):
    sprint = f"Rank {uuid.uuid4().hex[:8]}"
    a = _make(client, title="a", sprint=sprint)
    b = _make(client, title="b", sprint=sprint)
    c = _make(client, title="c", sprint=sprint)
    resp = client.patch(
        f"/api/tasks/{b['id']}/rank",
        json={"before_id": a["id"], "after_id": None},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["rank"] < a["rank"]
    assert _bucket_ids(client, sprint) == [b["id"], a["id"], c["id"]]


def test_reorder_middle_to_bottom(client):
    sprint = f"Rank {uuid.uuid4().hex[:8]}"
    a = _make(client, title="a", sprint=sprint)
    b = _make(client, title="b", sprint=sprint)
    c = _make(client, title="c", sprint=sprint)
    resp = client.patch(
        f"/api/tasks/{b['id']}/rank",
        json={"before_id": None, "after_id": c["id"]},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["rank"] > c["rank"]
    assert _bucket_ids(client, sprint) == [a["id"], c["id"], b["id"]]


def test_append_to_end_with_both_null(client):
    sprint = f"Rank {uuid.uuid4().hex[:8]}"
    a = _make(client, title="a", sprint=sprint)
    b = _make(client, title="b", sprint=sprint)
    c = _make(client, title="c", sprint=sprint)
    resp = client.patch(f"/api/tasks/{a['id']}/rank", json={})
    assert resp.status_code == 200, resp.text
    assert _bucket_ids(client, sprint) == [b["id"], c["id"], a["id"]]
    ranks = _ranks(client, sprint)
    assert ranks[a["id"]] > ranks[c["id"]]


def test_fractional_rank_lands_between_neighbors(client):
    sprint = f"Rank {uuid.uuid4().hex[:8]}"
    a = _make(client, title="a", sprint=sprint)
    b = _make(client, title="b", sprint=sprint)
    c = _make(client, title="c", sprint=sprint)
    resp = client.patch(
        f"/api/tasks/{c['id']}/rank",
        json={"before_id": b["id"], "after_id": a["id"]},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["rank"] == 1.5
    assert _bucket_ids(client, sprint) == [a["id"], c["id"], b["id"]]


# ---------- errors ----------

def test_unknown_ids_are_404(client):
    sprint = f"Rank {uuid.uuid4().hex[:8]}"
    a = _make(client, title="a", sprint=sprint)
    assert client.patch("/api/tasks/DEV-404/rank", json={}).status_code == 404
    resp = client.patch(
        f"/api/tasks/{a['id']}/rank", json={"before_id": "DEV-404"}
    )
    assert resp.status_code == 404
    resp = client.patch(
        f"/api/tasks/{a['id']}/rank", json={"after_id": "DEV-404"}
    )
    assert resp.status_code == 404


def test_self_and_contradictory_neighbors_are_422(client):
    sprint = f"Rank {uuid.uuid4().hex[:8]}"
    a = _make(client, title="a", sprint=sprint)
    b = _make(client, title="b", sprint=sprint)
    assert (
        client.patch(
            f"/api/tasks/{a['id']}/rank", json={"before_id": a["id"]}
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"/api/tasks/{a['id']}/rank",
            json={"before_id": b["id"], "after_id": b["id"]},
        ).status_code
        == 422
    )
    # after must precede before: a is before b, so after=a,before=... contradiction
    resp = client.patch(
        f"/api/tasks/{b['id']}/rank",
        json={"before_id": a["id"], "after_id": a["id"]},
    )
    assert resp.status_code == 422


def test_rank_requires_edit_permission(client, anon_client):
    sprint = f"Rank {uuid.uuid4().hex[:8]}"
    a = _make(client, title="a", sprint=sprint)
    assert anon_client.patch(f"/api/tasks/{a['id']}/rank", json={}).status_code == 401
    # viewer role lacks tasks.edit -> 403
    email = f"rankviewer-{uuid.uuid4().hex[:8]}@sprintflow.local"
    created = client.post(
        "/api/auth/users",
        json={"email": email, "name": "Rank Viewer", "password": "View1234!", "role": "viewer"},
    )
    assert created.status_code in (200, 201), created.text
    login = anon_client.post(
        "/api/auth/login", json={"email": email, "password": "View1234!"}
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    resp = anon_client.patch(
        f"/api/tasks/{a['id']}/rank",
        json={},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403


# ---------- cross-bucket ----------

def test_cross_status_move_lands_at_target_end(client):
    sprint = f"Rank {uuid.uuid4().hex[:8]}"
    mover = _make(client, title="mover", sprint=sprint, status="todo")
    d1 = _make(client, title="d1", sprint=sprint, status="done")
    d2 = _make(client, title="d2", sprint=sprint, status="done")
    resp = client.patch(
        f"/api/tasks/{mover['id']}/rank", json={"status": "done"}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "done"
    assert body["rank"] > d2["rank"]
    assert _bucket_ids(client, sprint, status="done") == [d1["id"], d2["id"], mover["id"]]
    assert mover["id"] not in _bucket_ids(client, sprint, status="todo")


def test_neighbor_bucket_is_adopted_without_explicit_status(client):
    sprint = f"Rank {uuid.uuid4().hex[:8]}"
    mover = _make(client, title="mover", sprint=sprint, status="todo")
    d1 = _make(client, title="d1", sprint=sprint, status="done")
    d2 = _make(client, title="d2", sprint=sprint, status="done")
    resp = client.patch(
        f"/api/tasks/{mover['id']}/rank",
        json={"before_id": d2["id"], "after_id": d1["id"]},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "done"
    assert _bucket_ids(client, sprint, status="done") == [d1["id"], mover["id"], d2["id"]]


def test_mixed_bucket_neighbors_are_422(client):
    sprint = f"Rank {uuid.uuid4().hex[:8]}"
    t1 = _make(client, title="t1", sprint=sprint, status="todo")
    d1 = _make(client, title="d1", sprint=sprint, status="done")
    resp = client.patch(
        f"/api/tasks/{t1['id']}/rank",
        json={"before_id": d1["id"], "after_id": t1["id"]},
    )
    assert resp.status_code in (404, 422)  # self-ref after_id is invalid first
    other = _make(client, title="t2", sprint=sprint, status="todo")
    resp = client.patch(
        f"/api/tasks/{other['id']}/rank",
        json={"before_id": d1["id"], "after_id": t1["id"]},
    )
    assert resp.status_code == 422


# ---------- NULL fallback ----------

def test_null_ranks_fall_back_to_rowid_order(client):
    resp = client.get("/api/tasks", params={"limit": 1000})
    assert resp.status_code == 200
    tasks = resp.json()
    assert len(tasks) >= 15
    # Fresh seeds all carry NULL rank and arrive in insertion (rowid) order.
    assert all(t["rank"] is None for t in tasks[:15])
    assert [t["id"] for t in tasks[:15]] == [f"DEV-{n}" for n in range(101, 116)]
