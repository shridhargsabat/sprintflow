"""Hermaguard Batch 2 regressions (MEDIUMs HG-03, HG-05..HG-11).

Backend-covered items (HG-03/10/11 are frontend-only, verified via build):

- HG-06: seed_demo_user hashed (bcrypt cost-12) before INSERT OR IGNORE, so
  every public POST /api/demo/reset burned ~0.25s CPU even with the row
  present. Now SELECT-before-hash.
- HG-07: add_task_link allowed a second 'subtask' parent while the parent
  read is LIMIT 1 (arbitrary). Now 422, first parent intact, same-link
  re-add still idempotent.
- HG-05: the 5MB import cap read content-length after Pydantic parsed the
  body, so chunked (length-less) bodies skipped it. Now an ASGI middleware
  413s over-cap lengths and length-less POST /api/import before parsing,
  plus client_max_body_size in nginx.
- HG-08: close/rollover checked the target's stored status without
  converging first, so window-ended targets passed. Now both converge
  before the target check.
- HG-09: PUT rename collision-checked via converging list_sprints(),
  incidentally closing unrelated expired sprints (even on 409). Now a
  non-converging raw id/name select.
"""
import db as db_lib


def _raw_sprint_status(sprint_id):
    with db_lib.get_conn() as conn:
        row = conn.execute(
            "SELECT status FROM sprints WHERE id = ?", (sprint_id,)
        ).fetchone()
        return row["status"] if row else None


def _create_task(client, title, **overrides):
    data = {
        "title": title,
        "dueDate": "2026-12-05",
        "status": "todo",
        "priority": "medium",
        "sprint": "Sprint 14",
        "points": 3,
        "tags": ["QA"],
    }
    data.update(overrides)
    resp = client.post("/api/tasks", json=data)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _link(client, task_id, linked_id, kind):
    return client.post(
        f"/api/tasks/{task_id}/links",
        json={"linked_task_id": linked_id, "kind": kind},
    )


def _create_sprint(client, name, start_date, length_days=5):
    resp = client.post(
        "/api/sprints",
        json={"name": name, "startDate": start_date, "lengthDays": length_days},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _sprint_tasks(client, sprint_id):
    resp = client.get("/api/tasks", params={"sprint": sprint_id})
    assert resp.status_code == 200
    return resp.json()


# ---------- HG-06: SELECT-before-hash ----------


def test_hg06_seed_demo_user_skips_hash_when_row_exists(client, monkeypatch):
    import bcrypt

    with db_lib.get_conn() as conn:
        db_lib.seed_demo_user(conn)  # real hash once: row now exists
        before = conn.execute(
            "SELECT password_hash FROM users WHERE email = ?",
            (db_lib.SEED_DEMO_EMAIL,),
        ).fetchone()["password_hash"]

    def _boom(*args, **kwargs):
        raise AssertionError("bcrypt.hashpw must not run when the row exists")

    monkeypatch.setattr(bcrypt, "hashpw", _boom)
    with db_lib.get_conn() as conn:
        db_lib.seed_demo_user(conn)  # must return before hashing
        after = conn.execute(
            "SELECT password_hash FROM users WHERE email = ?",
            (db_lib.SEED_DEMO_EMAIL,),
        ).fetchone()["password_hash"]
    assert after == before


def test_hg06_seed_demo_user_still_hashes_when_row_missing(client, monkeypatch):
    import bcrypt

    with db_lib.get_conn() as conn:
        conn.execute(
            "DELETE FROM users WHERE email = ?", (db_lib.SEED_DEMO_EMAIL,)
        )
    calls = []
    real_hashpw = bcrypt.hashpw

    def _counting(*args, **kwargs):
        calls.append(1)
        return real_hashpw(*args, **kwargs)

    monkeypatch.setattr(bcrypt, "hashpw", _counting)
    with db_lib.get_conn() as conn:
        db_lib.seed_demo_user(conn)
        row = conn.execute(
            "SELECT id FROM users WHERE email = ?", (db_lib.SEED_DEMO_EMAIL,)
        ).fetchone()
    assert len(calls) == 1
    assert row is not None


# ---------- HG-07: single subtask parent ----------


def test_hg07_second_subtask_parent_422_first_intact(client):
    p1 = _create_task(client, "HG07 parent one")["id"]
    p2 = _create_task(client, "HG07 parent two")["id"]
    child = _create_task(client, "HG07 child")["id"]
    assert _link(client, p1, child, "subtask").status_code == 201
    # Same link re-added stays idempotent (not a "second parent").
    assert _link(client, p1, child, "subtask").status_code == 201
    resp = _link(client, p2, child, "subtask")
    assert resp.status_code == 422, resp.text
    tasks = {t["id"]: t for t in client.get("/api/tasks").json()}
    assert tasks[child]["parent"]["id"] == p1
    assert [s["id"] for s in tasks[p1]["subtasks"]] == [child]
    assert tasks[p2]["subtasks"] == []


def test_hg07_second_parent_rejected_at_db_level(client):
    p1 = _create_task(client, "HG07 db P1")["id"]
    p2 = _create_task(client, "HG07 db P2")["id"]
    child = _create_task(client, "HG07 db child")["id"]
    from fastapi import HTTPException

    import pytest

    with db_lib.get_conn() as conn:
        db_lib.add_task_link(conn, p1, child, "subtask")
        with pytest.raises(HTTPException) as exc:
            db_lib.add_task_link(conn, p2, child, "subtask")
        assert exc.value.status_code == 422
        assert db_lib.links_for_task(conn, child)["parent"] == p1


# ---------- HG-05: import cap enforced pre-parse ----------


def _big_import_body(n_tasks=600, desc_len=10000):
    big = "x" * desc_len
    tasks = [
        {"id": f"hg05-big-{i}", "title": "t", "description": big}
        for i in range(n_tasks)
    ]
    return {"team": [], "tasks": tasks}


def test_hg05_over_cap_honest_length_413_and_data_intact(client):
    before = client.get("/api/tasks").json()
    resp = client.post("/api/import", json=_big_import_body())
    assert resp.status_code == 413, resp.text
    assert "too large" in resp.text.lower()
    assert client.get("/api/tasks").json() == before


def test_hg05_chunked_over_cap_rejected_and_data_intact(client):
    import json as json_mod

    before = client.get("/api/tasks").json()
    body = json_mod.dumps(_big_import_body()).encode("utf-8")
    assert len(body) > 5 * 1024 * 1024

    def _chunks():
        for i in range(0, len(body), 65536):
            yield body[i : i + 65536]

    resp = client.post(
        "/api/import",
        content=_chunks(),
        headers={"Content-Type": "application/json"},
    )
    assert resp.status_code == 413, resp.text
    assert client.get("/api/tasks").json() == before


def test_hg05_small_import_still_accepted(client):
    resp = client.post(
        "/api/import",
        json={"team": [], "tasks": [{"id": "hg05-ok", "title": "fine"}]},
    )
    assert resp.status_code == 200, resp.text


# ---------- HG-08: converge before the target check ----------


def test_hg08_rollover_into_window_ended_target_400(client):
    before_source = _sprint_tasks(client, "Sprint 14")
    assert any(t["status"] != "done" for t in before_source)
    target = _create_sprint(client, "HG08 Old Target", "2020-01-06")
    assert target["status"] == "planned"  # window ended, stored flag stale
    resp = client.post(
        "/api/sprints/Sprint 14/rollover", json={"target_sprint": target["id"]}
    )
    assert resp.status_code == 400, resp.text
    assert "closed" in resp.json()["detail"].lower()
    assert _sprint_tasks(client, "Sprint 14") == before_source
    # The failed op rolls back, so the stale flag persists until the next
    # converging read — which then reports the target as closed.
    by_id = {s["id"]: s for s in client.get("/api/sprints").json()}
    assert by_id[target["id"]]["status"] == "closed"


def test_hg08_close_with_rollover_to_window_ended_target_400(client):
    before_source = _sprint_tasks(client, "Sprint 14")
    target = _create_sprint(client, "HG08 Old Close Target", "2020-01-06")
    assert target["status"] == "planned"
    resp = client.post(
        "/api/sprints/Sprint 14/close", json={"rolloverTo": target["id"]}
    )
    assert resp.status_code == 400, resp.text
    assert "closed" in resp.json()["detail"].lower()
    # Failed close leaves the source open and its tasks untouched.
    assert _raw_sprint_status("Sprint 14") != "closed"
    assert _sprint_tasks(client, "Sprint 14") == before_source


# ---------- HG-09: rename collision check must not converge ----------


def test_hg09_rename_collision_409_leaves_other_statuses_untouched(client):
    old = _create_sprint(client, "HG09 Ancient Sprint", "2020-01-06")
    assert old["status"] == "planned"
    resp = client.put("/api/sprints/Sprint 14", json={"name": old["name"]})
    assert resp.status_code == 409, resp.text
    assert _raw_sprint_status(old["id"]) == "planned"
    # Successful renames still work and still 409 on seed collisions.
    assert (
        client.put("/api/sprints/Sprint 14", json={"name": "Sprint 15"}).status_code
        == 409
    )
    assert (
        client.put(
            "/api/sprints/Sprint 14", json={"name": "HG09 Renamed Fine"}
        ).status_code
        == 200
    )
