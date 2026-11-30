"""Black-box HTTP tests for task templates: /api/templates CRUD, 409s,
apply-to-task, seed-on-empty, and RBAC (reads need tasks.view, writes are
lead+ via tasks.delete, apply needs tasks.edit).

NOTE: the parent wires tasktemplates.router into app.py at merge time. Until
then this module mounts the router itself (guarded: a no-op once app.py
already includes it) so the suite stays green in isolation.
"""

import tasktemplates
from app import app

if not any(getattr(r, "path", "") == "/api/templates" for r in app.routes):
    app.include_router(tasktemplates.router)

TEMPLATE_KEYS = {
    "id",
    "name",
    "title_prefix",
    "description",
    "points",
    "priority",
    "tags",
    "checklist",
}

LEAD_EMAIL = "tmpllead@sprintflow.local"
LEAD_PASSWORD = "Tmpllead123!"
MEMBER_EMAIL = "tmplmember@sprintflow.local"
MEMBER_PASSWORD = "Tmplmember123!"
VIEWER_EMAIL = "tmplviewer@sprintflow.local"
VIEWER_PASSWORD = "Tmplviewer123!"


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


def _lead_headers(client):
    _ensure_user(client, LEAD_EMAIL, "Tmpl Lead", LEAD_PASSWORD, "lead")
    return _headers_for(client, LEAD_EMAIL, LEAD_PASSWORD)


def _member_headers(client):
    _ensure_user(client, MEMBER_EMAIL, "Tmpl Member", MEMBER_PASSWORD, "member")
    return _headers_for(client, MEMBER_EMAIL, MEMBER_PASSWORD)


def _viewer_headers(client):
    _ensure_user(client, VIEWER_EMAIL, "Tmpl Viewer", VIEWER_PASSWORD, "viewer")
    return _headers_for(client, VIEWER_EMAIL, VIEWER_PASSWORD)


def _all_templates(client, headers=None):
    resp = client.get("/api/templates", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _template_payload(**overrides):
    data = {
        "name": "Spike probe",
        "title_prefix": "[Spike] ",
        "description": "Time-boxed investigation.",
        "points": 3,
        "priority": "medium",
        "tags": ["Backend"],
        "checklist": ["Define question", "Time-box 2h"],
    }
    data.update(overrides)
    return data


# ---------- seeds ----------


def test_list_seeds_three_defaults_on_first_ensure(client):
    templates = _all_templates(client)
    names = {t["name"] for t in templates}
    assert {"Bug report", "Design review", "Deploy checklist"} <= names
    for t in templates:
        assert TEMPLATE_KEYS <= set(t), f"template missing keys: {t}"


def test_seed_only_when_table_empty(client):
    # Clear everything (seeds included) via the API, then the next read
    # must re-seed exactly the 3 defaults — and a second read must not
    # duplicate them.
    for t in _all_templates(client):
        resp = client.delete(f"/api/templates/{t['id']}")
        assert resp.status_code == 200, resp.text
    reseeded = _all_templates(client)
    assert sorted(t["name"] for t in reseeded) == [
        "Bug report",
        "Deploy checklist",
        "Design review",
    ]
    again = _all_templates(client)
    assert len(again) == 3


def test_seed_content_shape(client):
    by_name = {t["name"]: t for t in _all_templates(client)}
    bug = by_name["Bug report"]
    assert bug["title_prefix"] == "[Bug] "
    assert bug["priority"] == "high"
    assert bug["tags"] == ["QA"]
    assert bug["checklist"] == [
        "Reproduce locally",
        "Add regression test",
        "Verify fix",
    ]


# ---------- CRUD ----------


def test_create_read_update_delete_roundtrip(client):
    resp = client.post("/api/templates", json=_template_payload())
    assert resp.status_code == 201, resp.text
    created = resp.json()
    assert TEMPLATE_KEYS <= set(created)
    assert created["name"] == "Spike probe"
    tid = created["id"]
    try:
        got = client.get(f"/api/templates/{tid}")
        assert got.status_code == 200, got.text
        assert got.json()["title_prefix"] == "[Spike]"

        upd = client.put(
            f"/api/templates/{tid}",
            json=_template_payload(
                name="Spike probe v2", points=5, priority="high", tags=["API"]
            ),
        )
        assert upd.status_code == 200, upd.text
        assert upd.json()["name"] == "Spike probe v2"
        assert upd.json()["points"] == 5
        assert upd.json()["tags"] == ["API"]
    finally:
        assert client.delete(f"/api/templates/{tid}").status_code == 200
    assert client.get(f"/api/templates/{tid}").status_code == 404


def test_create_duplicate_name_409_case_insensitive(client):
    resp = client.post("/api/templates", json=_template_payload(name="Dup Probe"))
    assert resp.status_code == 201, resp.text
    tid = resp.json()["id"]
    try:
        dup = client.post("/api/templates", json=_template_payload(name="dup probe"))
        assert dup.status_code == 409, dup.text
    finally:
        client.delete(f"/api/templates/{tid}")


def test_rename_to_existing_name_409(client):
    r1 = client.post("/api/templates", json=_template_payload(name="Rename A"))
    r2 = client.post("/api/templates", json=_template_payload(name="Rename B"))
    assert r1.status_code == 201 and r2.status_code == 201
    try:
        clash = client.put(
            f"/api/templates/{r2.json()['id']}",
            json=_template_payload(name="rename a"),
        )
        assert clash.status_code == 409, clash.text
    finally:
        client.delete(f"/api/templates/{r1.json()['id']}")
        client.delete(f"/api/templates/{r2.json()['id']}")


def test_unknown_template_404(client):
    assert client.get("/api/templates/999999").status_code == 404
    assert (
        client.put("/api/templates/999999", json=_template_payload()).status_code
        == 404
    )
    assert client.delete("/api/templates/999999").status_code == 404
    assert (
        client.post("/api/templates/999999/apply", json={"sprint": "Sprint 14"}).status_code
        == 404
    )


def test_create_rejects_unknown_tag_and_blank_name(client):
    bad_tag = client.post(
        "/api/templates", json=_template_payload(tags=["NoSuchTag"])
    )
    assert bad_tag.status_code == 400, bad_tag.text
    blank = client.post("/api/templates", json=_template_payload(name="   "))
    assert blank.status_code == 400, blank.text


# ---------- apply ----------


def test_apply_creates_correct_task(client):
    resp = client.post(
        "/api/templates",
        json=_template_payload(
            name="Apply Probe",
            title_prefix="[Apply] ",
            description="Probe body.",
            points=5,
            priority="high",
            tags=["QA"],
            checklist=["Step one", "Step two"],
        ),
    )
    assert resp.status_code == 201, resp.text
    tid = resp.json()["id"]
    try:
        applied = client.post(
            f"/api/templates/{tid}/apply", json={"sprint": "Sprint 14"}
        )
        assert applied.status_code == 201, applied.text
        task = applied.json()
        assert task["title"] == "[Apply]"
        assert "Probe body." in task["description"]
        assert "- [ ] Step one" in task["description"]
        assert "- [ ] Step two" in task["description"]
        assert task["points"] == 5
        assert task["priority"] == "high"
        assert task["tags"] == ["QA"]
        assert task["sprint"] == "Sprint 14"
        assert task["status"] == "todo"
        assert task["assignees"] == []
        # The task really persisted and is fetchable via /api/tasks.
        listed = client.get("/api/tasks", params={"search": task["id"]}).json()
        assert any(t["id"] == task["id"] for t in listed)
    finally:
        client.delete(f"/api/templates/{tid}")


def test_apply_uses_template_name_when_prefix_empty(client):
    resp = client.post(
        "/api/templates", json=_template_payload(name="Prefixless", title_prefix="  ")
    )
    assert resp.status_code == 201, resp.text
    tid = resp.json()["id"]
    try:
        applied = client.post(
            f"/api/templates/{tid}/apply", json={"sprint": "Sprint 14"}
        )
        assert applied.status_code == 201, applied.text
        assert applied.json()["title"] == "Prefixless"
    finally:
        client.delete(f"/api/templates/{tid}")


def test_apply_rejects_blank_sprint(client):
    by_name = {t["name"]: t for t in _all_templates(client)}
    resp = client.post(
        f"/api/templates/{by_name['Bug report']['id']}/apply", json={"sprint": "  "}
    )
    assert resp.status_code == 400, resp.text


# ---------- RBAC ----------


def test_reads_open_to_all_roles(client):
    for headers in (_lead_headers(client), _member_headers(client), _viewer_headers(client)):
        templates = _all_templates(client, headers)
        assert len(templates) >= 3
        one = client.get(f"/api/templates/{templates[0]['id']}", headers=headers)
        assert one.status_code == 200, one.text


def test_writes_lead_plus_only(client):
    payload = _template_payload(name="RBAC Probe")
    assert (
        client.post("/api/templates", json=payload, headers=_member_headers(client)).status_code
        == 403
    )
    assert (
        client.post("/api/templates", json=payload, headers=_viewer_headers(client)).status_code
        == 403
    )
    created = client.post("/api/templates", json=payload, headers=_lead_headers(client))
    assert created.status_code == 201, created.text
    tid = created.json()["id"]
    try:
        assert (
            client.put(
                f"/api/templates/{tid}",
                json=_template_payload(name="RBAC Probe v2"),
                headers=_member_headers(client),
            ).status_code
            == 403
        )
        assert (
            client.delete(
                f"/api/templates/{tid}", headers=_member_headers(client)
            ).status_code
            == 403
        )
        upd = client.put(
            f"/api/templates/{tid}",
            json=_template_payload(name="RBAC Probe v2"),
            headers=_lead_headers(client),
        )
        assert upd.status_code == 200, upd.text
    finally:
        assert (
            client.delete(f"/api/templates/{tid}", headers=_lead_headers(client)).status_code
            == 200
        )


def test_apply_needs_tasks_edit(client):
    by_name = {t["name"]: t for t in _all_templates(client)}
    tid = by_name["Bug report"]["id"]
    denied = client.post(
        f"/api/templates/{tid}/apply",
        json={"sprint": "Sprint 14"},
        headers=_viewer_headers(client),
    )
    assert denied.status_code == 403, denied.text
    allowed = client.post(
        f"/api/templates/{tid}/apply",
        json={"sprint": "Sprint 14"},
        headers=_member_headers(client),
    )
    assert allowed.status_code == 201, allowed.text


def test_apply_logs_created_trail_entry(client):
    resp = client.post(
        "/api/templates",
        json=_template_payload(name="Trail Probe", title_prefix="[Trail] "),
    )
    assert resp.status_code == 201, resp.text
    tid = resp.json()["id"]
    try:
        applied = client.post(
            f"/api/templates/{tid}/apply", json={"sprint": "Sprint 14"}
        )
        assert applied.status_code == 201, applied.text
        task = applied.json()
        trail = client.get(f"/api/tasks/{task['id']}/activity")
        assert trail.status_code == 200, trail.text
        entries = trail.json()
        assert len(entries) == 1
        assert entries[0]["action"] == "created"
        assert entries[0]["newValue"] == task["title"]
    finally:
        client.delete(f"/api/templates/{tid}")
