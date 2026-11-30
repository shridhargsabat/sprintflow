"""Hermaguard Batch 3 (LOWs): HG-12/13/14/15/17/21 regression tests."""
import pytest


def _task_base(**overrides):
    base = {"title": "hg3 task", "dueDate": "2026-12-05"}
    base.update(overrides)
    return base


# ---------- HG-12: dueDate must be a real YYYY-MM-DD date ----------

@pytest.mark.parametrize("bad", ["abcd", "2026-13-01", "2026-02-30", "12/05/2026", "tomorrow"])
def test_hg12_garbage_due_date_422(client, bad):
    resp = client.post("/api/tasks", json=_task_base(dueDate=bad))
    assert resp.status_code == 422, resp.text


def test_hg12_valid_due_date_passes(client):
    resp = client.post("/api/tasks", json=_task_base(dueDate="2026-12-05"))
    assert resp.status_code == 201, resp.text
    assert resp.json()["dueDate"] == "2026-12-05"


def test_hg12_import_row_bad_due_date_400(client):
    resp = client.post("/api/import", json={
        "team": [], "tasks": [{"id": "HG12-1", "title": "t", "dueDate": "abcd"}],
    })
    assert resp.status_code == 400, resp.text
    assert "tasks[0].dueDate" in resp.text


# ---------- HG-13: float / decimal assignee ids rejected ----------

def _admin_id(client):
    resp = client.get("/api/users/directory")
    assert resp.status_code == 200
    me = next(u for u in resp.json() if u["email"] == "admin@sprintflow.local")
    return me["id"]


@pytest.mark.parametrize("bad_id", [2.5, 1.0, "2.5", "3.0", "2e3"])
def test_hg13_non_integer_assignee_400(client, bad_id):
    resp = client.post("/api/tasks", json=_task_base(
        assignees=[{"type": "user", "id": bad_id}]))
    assert resp.status_code == 400, resp.text
    assert "Invalid assignee user id" in resp.text


@pytest.mark.parametrize("good_id", ["__ADMIN__", 0])
def test_hg13_int_and_numeric_string_still_convert(client, good_id):
    admin_id = _admin_id(client)
    raw = str(admin_id) if good_id == "__ADMIN__" else admin_id
    resp = client.post("/api/tasks", json=_task_base(
        assignees=[{"type": "user", "id": raw}]))
    assert resp.status_code == 201, resp.text
    assert resp.json()["assignees"][0]["id"] == admin_id


# ---------- HG-14: >72-byte passwords fail cleanly ----------

def test_hg14_create_user_long_password_no_bcrypt_leak(client):
    resp = client.post("/api/auth/users", json={
        "email": "hg14-long@sprintflow.local", "name": "HG14 Long",
        "password": "x" * 73, "role": "viewer",
    })
    assert resp.status_code in (400, 422), resp.text
    lowered = resp.text.lower()
    assert "bcrypt" not in lowered and "truncate" not in lowered


def test_hg14_update_user_long_password_no_bcrypt_leak(client):
    created = client.post("/api/auth/users", json={
        "email": "hg14-upd@sprintflow.local", "name": "HG14 Upd",
        "password": "Upd12345!", "role": "viewer",
    })
    assert created.status_code == 201, created.text
    uid = created.json()["id"]
    resp = client.put(f"/api/auth/users/{uid}", json={"password": "y" * 100})
    assert resp.status_code in (400, 422), resp.text
    lowered = resp.text.lower()
    assert "bcrypt" not in lowered and "truncate" not in lowered


def test_hg14_multibyte_over_72_bytes_generic_400(client):
    # 30 emoji = 30 chars (passes char cap) but 120 bytes (over bcrypt cap).
    resp = client.post("/api/auth/users", json={
        "email": "hg14-emoji@sprintflow.local", "name": "HG14 Emoji",
        "password": "\U0001f600" * 30, "role": "viewer",
    })
    assert resp.status_code == 400, resp.text
    assert "too long" in resp.text.lower()
    lowered = resp.text.lower()
    assert "bcrypt" not in lowered and "truncate" not in lowered


def test_hg14_72_char_password_still_works(client):
    resp = client.post("/api/auth/users", json={
        "email": "hg14-ok@sprintflow.local", "name": "HG14 Ok",
        "password": "z" * 72, "role": "viewer",
    })
    assert resp.status_code == 201, resp.text


# ---------- HG-15: directory requires team.view ----------

def test_hg15_directory_forbidden_to_viewer(client, anon_client):
    client.post("/api/auth/users", json={
        "email": "hg15-viewer@sprintflow.local", "name": "HG15 Viewer",
        "password": "Viewer123!", "role": "viewer",
    })
    login = anon_client.post("/api/auth/login", json={
        "email": "hg15-viewer@sprintflow.local", "password": "Viewer123!"})
    assert login.status_code == 200
    token = login.json()["access_token"]
    resp = anon_client.get("/api/users/directory",
                           headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 403, resp.text
    assert anon_client.get("/api/users/directory").status_code == 401


def test_hg15_directory_open_to_member(client, anon_client):
    client.post("/api/auth/users", json={
        "email": "hg15-member@sprintflow.local", "name": "HG15 Member",
        "password": "Member123!", "role": "member",
    })
    login = anon_client.post("/api/auth/login", json={
        "email": "hg15-member@sprintflow.local", "password": "Member123!"})
    assert login.status_code == 200
    resp = anon_client.get("/api/users/directory", headers={
        "Authorization": f"Bearer {login.json()['access_token']}"})
    assert resp.status_code == 200, resp.text
    assert isinstance(resp.json(), list)


# ---------- HG-17: max 20 tags per task ----------

def _ensure_tags(client, n, prefix="hg3-tag"):
    names = [f"{prefix}-{i:02d}" for i in range(n)]
    for name in names:
        resp = client.post("/api/tags", json={"name": name})
        assert resp.status_code in (200, 201, 409), resp.text
    return names


def test_hg17_21_tags_400_20_tags_ok(client):
    names21 = _ensure_tags(client, 21)
    resp = client.post("/api/tasks", json=_task_base(tags=names21))
    assert resp.status_code == 400, resp.text
    assert "20" in resp.text
    resp = client.post("/api/tasks", json=_task_base(tags=names21[:20]))
    assert resp.status_code == 201, resp.text


def test_hg17_import_enforces_same_cap(client):
    tags21 = [f"hg3-imp-{i:02d}" for i in range(21)]
    resp = client.post("/api/import", json={
        "team": [], "tasks": [{"id": "HG17-1", "title": "t", "tags": tags21}],
    })
    assert resp.status_code == 400, resp.text
    assert "tags" in resp.text.lower()


# ---------- HG-21: CORS restricted ----------

def test_hg21_disallowed_origin_gets_no_acao_echo(client):
    resp = client.get("/api/health", headers={"Origin": "https://evil.example.com"})
    assert resp.status_code == 200
    assert "access-control-allow-origin" not in resp.headers


def test_hg21_allowed_origin_echoed(client):
    resp = client.get(
        "/api/health",
        headers={"Origin": "https://sprintflow.ai-automation-hub.tech"},
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == \
        "https://sprintflow.ai-automation-hub.tech"
