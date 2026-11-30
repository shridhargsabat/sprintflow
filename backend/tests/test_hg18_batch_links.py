"""HG-18: list_tasks must batch task-links instead of per-task N+1 queries.

Shape lock: list_tasks' embedded parent/subtasks/related must equal the
reference reconstruction from the (untouched) links_for_task +
link_summaries helpers — the exact pre-fix link_payload_for_task logic —
for every task in the listing. Plus structural invariants (parent id,
subtask rowid order, related bidirectionality + id sort).

Query bound: listing N tasks must issue <= 2 task_links queries
(one batched links query; pre-fix it was 3 per task).
"""
import contextlib
import json

import db as db_lib


def _payload(title="HG18 task", **overrides):
    data = {
        "title": title,
        "description": "created by test_hg18_batch_links",
        "assignees": [],
        "dueDate": "2026-12-05",
        "status": "todo",
        "priority": "medium",
        "sprint": "Sprint 14",
        "points": 3,
        "tags": [],
    }
    data.update(overrides)
    return data


def _create(client, **overrides):
    resp = client.post("/api/tasks", json=_payload(**overrides))
    assert resp.status_code == 201, resp.text
    return resp.json()


def _seed_linked_tasks(client):
    """Parent + 2 children, a related pair, a cross related edge, a loner."""
    parent = _create(client, title="HG18 parent")["id"]
    c1 = _create(client, title="HG18 child one")["id"]
    c2 = _create(client, title="HG18 child two")["id"]
    r1 = _create(client, title="HG18 rel A")["id"]
    r2 = _create(client, title="HG18 rel B")["id"]
    loner = _create(client, title="HG18 loner")["id"]
    with db_lib.get_conn() as conn:
        db_lib.add_task_link(conn, parent, c1, "subtask")
        db_lib.add_task_link(conn, parent, c2, "subtask")
        db_lib.add_task_link(conn, r1, r2, "related")
        db_lib.add_task_link(conn, c1, r1, "related")
    return {
        "parent": parent,
        "c1": c1,
        "c2": c2,
        "r1": r1,
        "r2": r2,
        "loner": loner,
    }


def _reference_link_payload(conn, task_id):
    """Pre-fix link_payload_for_task logic via the untouched low-level helpers."""
    links = db_lib.links_for_task(conn, task_id)
    ids = [i for i in [links["parent"], *links["subtasks"], *links["related"]] if i]
    summaries = db_lib.link_summaries(conn, ids)
    return {
        "parent": summaries.get(links["parent"]) if links["parent"] else None,
        "subtasks": [summaries[i] for i in links["subtasks"] if i in summaries],
        "related": [summaries[i] for i in links["related"] if i in summaries],
    }


def test_list_tasks_link_shape_matches_reference(client):
    ids = _seed_linked_tasks(client)
    listed = {t["id"]: t for t in db_lib.list_tasks()}
    with db_lib.get_conn() as conn:
        for tid, task in listed.items():
            got = {
                "parent": task["parent"],
                "subtasks": task["subtasks"],
                "related": task["related"],
            }
            expected = _reference_link_payload(conn, tid)
            assert json.dumps(got, sort_keys=True) == json.dumps(
                expected, sort_keys=True
            ), f"link shape drift for {tid}"
    # Structural invariants on the seeded graph.
    assert listed[ids["c1"]]["parent"]["id"] == ids["parent"]
    assert listed[ids["c2"]]["parent"]["id"] == ids["parent"]
    assert listed[ids["parent"]]["parent"] is None
    assert [s["id"] for s in listed[ids["parent"]]["subtasks"]] == [
        ids["c1"],
        ids["c2"],
    ]
    assert [r["id"] for r in listed[ids["r1"]]["related"]] == sorted(
        [ids["r2"], ids["c1"]]
    )
    assert [r["id"] for r in listed[ids["r2"]]["related"]] == [ids["r1"]]
    assert [r["id"] for r in listed[ids["c1"]]["related"]] == [ids["r1"]]
    assert listed[ids["loner"]]["parent"] is None
    assert listed[ids["loner"]]["subtasks"] == []
    assert listed[ids["loner"]]["related"] == []
    assert set(listed[ids["c1"]]["parent"].keys()) == {
        "id",
        "title",
        "status",
        "points",
    }


def test_list_tasks_link_queries_batched(client, monkeypatch):
    ids = _seed_linked_tasks(client)
    assert len(ids) == 6
    real_get_conn = db_lib.get_conn
    counter = {"task_links": 0}

    class _ConnProxy:
        def __init__(self, conn):
            self._conn = conn

        def execute(self, sql, *args):
            if "task_links" in str(sql):
                counter["task_links"] += 1
            return self._conn.execute(sql, *args)

        def __getattr__(self, name):
            return getattr(self._conn, name)

    @contextlib.contextmanager
    def _counting_get_conn(db_path=None):
        with real_get_conn(db_path) as conn:
            yield _ConnProxy(conn)

    monkeypatch.setattr(db_lib, "get_conn", _counting_get_conn)
    tasks = db_lib.list_tasks()
    assert len(tasks) >= 6
    assert counter["task_links"] <= 2, (
        f"N+1: {counter['task_links']} task_links queries for {len(tasks)} tasks"
    )
