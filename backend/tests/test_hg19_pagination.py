"""Black-box HTTP tests for HG-19 task pagination (GET /api/tasks ?limit=&offset=).

Contract: same array envelope as before (backward compatible — no params
means the full list up to the default limit); default limit 200, max 1000,
offset floors at 0. Out-of-range values clamp, never 422.
"""
import db as db_lib


def _all(client):
    resp = client.get("/api/tasks")
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, list), "tasks envelope must stay a bare array"
    return body


def _payload(title="HG-19 page probe", **overrides):
    data = {
        "title": title,
        "description": "hg19 pagination probe",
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


# ---------- default (backward compat) ----------

def test_default_list_returns_full_seed_set_as_array(client):
    tasks = _all(client)
    assert len(tasks) >= 15, "seed set must arrive untruncated by the default limit"
    assert {t["id"] for t in tasks} >= {f"DEV-{n}" for n in range(101, 116)}


def test_default_limit_is_200(client):
    assert db_lib.TASKS_DEFAULT_LIMIT == 200
    assert db_lib.TASKS_MAX_LIMIT == 1000
    assert db_lib.clamp_tasks_page(None, None) == (200, 0)


# ---------- limit / offset ----------

def test_limit_returns_first_page_in_canonical_order(client):
    full = _all(client)
    resp = client.get("/api/tasks", params={"limit": 5})
    assert resp.status_code == 200
    page = resp.json()
    assert isinstance(page, list)
    assert [t["id"] for t in page] == [t["id"] for t in full[:5]]


def test_offset_pages_without_overlap_or_gaps(client):
    full = _all(client)
    ids = [t["id"] for t in full]
    p1 = client.get("/api/tasks", params={"limit": 5, "offset": 0}).json()
    p2 = client.get("/api/tasks", params={"limit": 5, "offset": 5}).json()
    p3 = client.get("/api/tasks", params={"limit": 5, "offset": 10}).json()
    assert [t["id"] for t in p1] == ids[0:5]
    assert [t["id"] for t in p2] == ids[5:10]
    assert [t["id"] for t in p3] == ids[10:15]
    assert len({*(t["id"] for t in p1), *(t["id"] for t in p2), *(t["id"] for t in p3)}) == 15


def test_frontend_pager_strategy_exhausts_to_full_list(client):
    """Mirror of useBoard.fetchAllTasks: limit=4 pages until a short page."""
    full = _all(client)
    got = []
    offset = 0
    for _ in range(100):  # sanity cap; seed converges in ~4 pages
        resp = client.get("/api/tasks", params={"limit": 4, "offset": offset})
        assert resp.status_code == 200
        page = resp.json()
        got.extend(page)
        if len(page) < 4:
            break
        offset += len(page)
    assert [t["id"] for t in got] == [t["id"] for t in full]


def test_limit_offset_combine_with_filters(client):
    full = _all(client)
    want = [t["id"] for t in full if t["status"] == "todo"][:2]
    resp = client.get("/api/tasks", params={"status": "todo", "limit": 2})
    assert resp.status_code == 200
    assert [t["id"] for t in resp.json()] == want
    resp = client.get("/api/tasks", params={"status": "todo", "limit": 2, "offset": 2})
    assert resp.status_code == 200
    rest = [t["id"] for t in full if t["status"] == "todo"][2:4]
    assert [t["id"] for t in resp.json()] == rest


def test_offset_past_end_returns_empty_list(client):
    resp = client.get("/api/tasks", params={"limit": 5, "offset": 100000})
    assert resp.status_code == 200
    assert resp.json() == []


# ---------- clamping (never 422) ----------

def test_limit_over_max_clamps_without_422(client):
    full = _all(client)
    resp = client.get("/api/tasks", params={"limit": 5000})
    assert resp.status_code == 200
    assert [t["id"] for t in resp.json()] == [t["id"] for t in full]


def test_limit_zero_clamps_to_one(client):
    full = _all(client)
    resp = client.get("/api/tasks", params={"limit": 0})
    assert resp.status_code == 200
    assert [t["id"] for t in resp.json()] == [t["id"] for t in full[:1]]


def test_negative_offset_treated_as_zero(client):
    full = _all(client)
    resp = client.get("/api/tasks", params={"limit": 5, "offset": -50})
    assert resp.status_code == 200
    assert [t["id"] for t in resp.json()] == [t["id"] for t in full[:5]]


def test_clamp_helper_bounds():
    assert db_lib.clamp_tasks_page(None, None) == (200, 0)
    assert db_lib.clamp_tasks_page(50, 10) == (50, 10)
    assert db_lib.clamp_tasks_page(1000, 0) == (1000, 0)
    assert db_lib.clamp_tasks_page(1001, 0) == (1000, 0)
    assert db_lib.clamp_tasks_page(10**9, 0) == (1000, 0)
    assert db_lib.clamp_tasks_page(0, 0) == (1, 0)
    assert db_lib.clamp_tasks_page(-7, -3) == (1, 0)
    assert db_lib.clamp_tasks_page("junk", None) == (200, 0)
