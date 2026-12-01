"""D-M2 parity: bulk move_sprint and template apply must also reject closed
sprint targets (the guard originally landed on task create/PUT only).
Each test builds its OWN scratch sprint so shared sprint state is untouched.
"""

from datetime import date, timedelta


def _future(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


def _closed_sprint(client, name: str) -> str:
    resp = client.post(
        "/api/sprints",
        json={"name": name, "startDate": _future(30), "lengthDays": 5},
    )
    assert resp.status_code == 201, resp.text
    sprint_id = resp.json()["id"]
    closed = client.post(f"/api/sprints/{sprint_id}/close", json={})
    assert closed.status_code == 200, closed.text
    return sprint_id


def test_bulk_move_into_closed_sprint_400_and_mutates_nothing(client):
    target = _closed_sprint(client, "Bulk Closed Target")
    before = {t["id"]: t["sprint"] for t in client.get("/api/tasks").json()}
    any_id = next(iter(before))

    resp = client.post(
        "/api/tasks/bulk",
        json={"task_ids": [any_id], "op": "move_sprint", "sprint": target},
    )
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == f"Cannot move task to closed sprint: {target}"

    after = {t["id"]: t["sprint"] for t in client.get("/api/tasks").json()}
    assert after == before


def test_template_apply_into_closed_sprint_400_and_creates_nothing(client):
    target = _closed_sprint(client, "Template Closed Target")
    tpl = client.post(
        "/api/templates",
        json={
            "name": "Closed-target probe",
            "title_prefix": "[Closed] ",
            "description": "",
            "points": 2,
            "priority": "low",
            "tags": ["Backend"],
            "checklist": [],
        },
    )
    assert tpl.status_code == 201, tpl.text
    tid = tpl.json()["id"]
    try:
        before = {t["id"] for t in client.get("/api/tasks").json()}
        resp = client.post(f"/api/templates/{tid}/apply", json={"sprint": target})
        assert resp.status_code == 400, resp.text
        assert resp.json()["detail"] == f"Cannot move task to closed sprint: {target}"
        after = {t["id"] for t in client.get("/api/tasks").json()}
        assert after == before
    finally:
        client.delete(f"/api/templates/{tid}")
