"""Task-template endpoints for the SprintFlow API (P2: task templates).

Self-contained by design: this module owns its APIRouter, its pydantic
models, and its schema management (lazy CREATE TABLE IF NOT EXISTS plus
default seeding). It imports only get_conn/require_permissions and touches
shared tables (tasks, tags, task_tags, app_settings, sprints) through raw
SQL so it never conflicts with sibling feature work in db.py/models.py.
The parent wires `router` into app.py.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import require_permissions
from db import ACTIVITY_ACTION_CREATED, get_conn, log_activity, require_target_sprint_open

router = APIRouter(prefix="/api")

PriorityType = Literal["critical", "high", "medium", "low"]

# Mirrors db.DEFAULT_POINTS_SCALE / db.POINTS_SCALE_SETTING_KEY (read live;
# the local copy is only the fallback when the setting row is missing).
_FALLBACK_POINTS_SCALE = [1, 2, 3, 5, 8, 13]
_POINTS_SCALE_KEY = "points_scale"

# Mirrors tasks.CREATE_ID_MAX_ATTEMPTS (H1): DEV-* ids are SELECT-max+1,
# so concurrent creators can collide; retry with a recomputed id.
CREATE_ID_MAX_ATTEMPTS = 3

# Mirrors db.MAX_TASK_TAGS (HG-17): caps the per-entry validation loop.
MAX_TEMPLATE_TAGS = 20


class TemplatePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    title_prefix: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=10000)
    points: int = Field(default=3, ge=1, le=50)
    priority: PriorityType = "medium"
    tags: List[str] = Field(default_factory=list)
    checklist: List[str] = Field(default_factory=list)


class TemplateApplyPayload(BaseModel):
    sprint: str = Field(..., min_length=1, max_length=100)


DEFAULT_TEMPLATES: List[Dict[str, Any]] = [
    {
        "name": "Bug report",
        "title_prefix": "[Bug] ",
        "description": "Steps to reproduce:\n1. \n2. \n\nExpected:\n\nActual:",
        "points": 3,
        "priority": "high",
        "tags": ["QA"],
        "checklist": ["Reproduce locally", "Add regression test", "Verify fix"],
    },
    {
        "name": "Design review",
        "title_prefix": "[Design] ",
        "description": "Review the attached mocks against the design system.",
        "points": 2,
        "priority": "medium",
        "tags": ["Design"],
        "checklist": [
            "Check spacing/typography",
            "Verify dark mode",
            "Confirm responsive behavior",
        ],
    },
    {
        "name": "Deploy checklist",
        "title_prefix": "[Deploy] ",
        "description": "Production deploy runbook.",
        "points": 3,
        "priority": "high",
        "tags": ["DevOps"],
        "checklist": [
            "Confirm CI green",
            "Snapshot database",
            "Deploy + smoke test",
            "Monitor error rates",
        ],
    },
]


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Create the task_templates table and seed defaults when empty.

    Lazy + idempotent: every endpoint calls this first, so the table
    exists even though init_db() (owned by the parent) never mentions
    it. Seeds land only when the table is completely empty — user
    templates are never clobbered, and deleting one seed never
    resurrects the others.
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS task_templates (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            title_prefix TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            points INTEGER NOT NULL DEFAULT 3,
            priority TEXT NOT NULL DEFAULT 'medium',
            tags TEXT NOT NULL DEFAULT '[]',
            checklist TEXT NOT NULL DEFAULT '[]'
        )
        """
    )
    count = conn.execute("SELECT COUNT(*) FROM task_templates").fetchone()[0]
    if count == 0:
        for seed in DEFAULT_TEMPLATES:
            conn.execute(
                """
                INSERT INTO task_templates
                    (name, title_prefix, description, points, priority, tags, checklist)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    seed["name"],
                    seed["title_prefix"],
                    seed["description"],
                    seed["points"],
                    seed["priority"],
                    json.dumps(seed["tags"]),
                    json.dumps(seed["checklist"]),
                ),
            )


def _row_to_template(row: sqlite3.Row) -> Dict[str, Any]:
    try:
        tags = json.loads(row["tags"])
        tags = tags if isinstance(tags, list) else []
    except (ValueError, TypeError):
        tags = []
    try:
        checklist = json.loads(row["checklist"])
        checklist = checklist if isinstance(checklist, list) else []
    except (ValueError, TypeError):
        checklist = []
    return {
        "id": row["id"],
        "name": row["name"],
        "title_prefix": row["title_prefix"],
        "description": row["description"],
        "points": row["points"],
        "priority": row["priority"],
        "tags": tags,
        "checklist": checklist,
    }


def _get_template_or_404(conn: sqlite3.Connection, template_id: int) -> Dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM task_templates WHERE id = ?", (template_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Template not found")
    return _row_to_template(row)


def _validate_tag_names(conn: sqlite3.Connection, tags: List[Any]) -> List[str]:
    """Canonicalize template tags against the tag master (400 on unknown).

    Mirrors db.validate_tags semantics for the pieces templates need:
    names match case-insensitively (slug ids accepted for compatibility),
    output is canonical NAMEs, deduped order-preserving. Unlike tasks,
    there is no ["Frontend"] default — [] means untagged.
    """
    if len(tags) > MAX_TEMPLATE_TAGS:
        raise HTTPException(
            status_code=400,
            detail=f"Too many tags: max {MAX_TEMPLATE_TAGS} per template (got {len(tags)})",
        )
    canonical: List[str] = []
    seen = set()
    for tag in tags:
        if not isinstance(tag, str) or not tag.strip():
            raise HTTPException(status_code=400, detail=f"Unknown tag: {tag!r}")
        row = conn.execute(
            """
            SELECT name FROM tags
            WHERE name = ? COLLATE NOCASE OR id = ? COLLATE NOCASE
            ORDER BY CASE WHEN name = ? COLLATE NOCASE THEN 0 ELSE 1 END
            """,
            (tag, tag, tag),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=400, detail=f"Unknown tag: {tag}")
        name = str(row["name"])
        if name.lower() not in seen:
            seen.add(name.lower())
            canonical.append(name)
    return canonical


def _clean_str_list(values: List[Any], field: str, max_len: int) -> List[str]:
    cleaned: List[str] = []
    for v in values:
        if not isinstance(v, str):
            raise HTTPException(
                status_code=400, detail=f"Invalid {field} entry: {v!r} (expected a string)"
            )
        s = v.strip()
        if not s:
            continue
        if len(s) > max_len:
            raise HTTPException(
                status_code=400,
                detail=f"{field} entry too long (max {max_len} chars)",
            )
        cleaned.append(s)
    return cleaned


def _points_scale(conn: sqlite3.Connection) -> List[int]:
    row = conn.execute(
        "SELECT value FROM app_settings WHERE key = ?", (_POINTS_SCALE_KEY,)
    ).fetchone()
    if row is None:
        return list(_FALLBACK_POINTS_SCALE)
    try:
        raw = json.loads(row["value"])
    except (ValueError, TypeError):
        return list(_FALLBACK_POINTS_SCALE)
    if (
        not isinstance(raw, list)
        or not raw
        or any(isinstance(v, bool) or not isinstance(v, int) for v in raw)
    ):
        return list(_FALLBACK_POINTS_SCALE)
    return list(raw)


def _require_points_in_scale(conn: sqlite3.Connection, points: int) -> None:
    scale = _points_scale(conn)
    if points not in scale:
        raise HTTPException(
            status_code=400,
            detail=f"Points {points} is not in the configured scale {scale}",
        )


def _next_task_id(conn: sqlite3.Connection) -> str:
    rows = conn.execute("SELECT id FROM tasks WHERE id LIKE 'DEV-%'").fetchall()
    max_num = 100
    for r in rows:
        try:
            num = int(str(r["id"]).split("-")[1])
            if num > max_num:
                max_num = num
        except (IndexError, ValueError):
            continue
    return f"DEV-{max_num + 1}"


def _next_rank(conn: sqlite3.Connection, sprint: str, status: str) -> float:
    row = conn.execute(
        'SELECT MAX("rank") AS m FROM tasks WHERE sprint = ? AND status = ?',
        (sprint, status),
    ).fetchone()
    top = row["m"] if row is not None else None
    return float(top) + 1.0 if top is not None else 1.0


# Lead+ gate: tasks.delete is held by admin+lead only (members/viewers
# lack it), so it encodes "lead or above" without a new permission.
LeadOrAbove = require_permissions("tasks.delete")


@router.get("/templates")
def list_templates(
    _user: Dict[str, Any] = Depends(require_permissions("tasks.view")),
) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        ensure_schema(conn)
        rows = conn.execute(
            "SELECT * FROM task_templates ORDER BY name COLLATE NOCASE ASC"
        ).fetchall()
        return [_row_to_template(r) for r in rows]


@router.get("/templates/{template_id}")
def get_template(
    template_id: int,
    _user: Dict[str, Any] = Depends(require_permissions("tasks.view")),
) -> Dict[str, Any]:
    with get_conn() as conn:
        ensure_schema(conn)
        return _get_template_or_404(conn, template_id)


@router.post("/templates", status_code=201)
def create_template(
    payload: TemplatePayload,
    _user: Dict[str, Any] = Depends(LeadOrAbove),
) -> Dict[str, Any]:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Template name must not be blank")
    with get_conn() as conn:
        ensure_schema(conn)
        tags = _validate_tag_names(conn, payload.tags)
        checklist = _clean_str_list(payload.checklist, "checklist", 200)
        dup = conn.execute(
            "SELECT 1 FROM task_templates WHERE name = ? COLLATE NOCASE", (name,)
        ).fetchone()
        if dup:
            raise HTTPException(
                status_code=409, detail=f"Template already exists: {name}"
            )
        try:
            cur = conn.execute(
                """
                INSERT INTO task_templates
                    (name, title_prefix, description, points, priority, tags, checklist)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name,
                    payload.title_prefix.strip(),
                    payload.description.strip(),
                    payload.points,
                    payload.priority,
                    json.dumps(tags),
                    json.dumps(checklist),
                ),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(
                status_code=409, detail=f"Template already exists: {name}"
            )
        return _get_template_or_404(conn, cur.lastrowid)


@router.put("/templates/{template_id}")
def update_template(
    template_id: int,
    payload: TemplatePayload,
    _user: Dict[str, Any] = Depends(LeadOrAbove),
) -> Dict[str, Any]:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Template name must not be blank")
    with get_conn() as conn:
        ensure_schema(conn)
        existing = conn.execute(
            "SELECT id FROM task_templates WHERE id = ?", (template_id,)
        ).fetchone()
        if existing is None:
            raise HTTPException(status_code=404, detail="Template not found")
        tags = _validate_tag_names(conn, payload.tags)
        checklist = _clean_str_list(payload.checklist, "checklist", 200)
        clash = conn.execute(
            "SELECT id FROM task_templates WHERE name = ? COLLATE NOCASE AND id != ?",
            (name, template_id),
        ).fetchone()
        if clash:
            raise HTTPException(
                status_code=409, detail=f"Template already exists: {name}"
            )
        try:
            conn.execute(
                """
                UPDATE task_templates
                SET name = ?, title_prefix = ?, description = ?,
                    points = ?, priority = ?, tags = ?, checklist = ?
                WHERE id = ?
                """,
                (
                    name,
                    payload.title_prefix.strip(),
                    payload.description.strip(),
                    payload.points,
                    payload.priority,
                    json.dumps(tags),
                    json.dumps(checklist),
                    template_id,
                ),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(
                status_code=409, detail=f"Template already exists: {name}"
            )
        return _get_template_or_404(conn, template_id)


@router.delete("/templates/{template_id}")
def delete_template(
    template_id: int,
    _user: Dict[str, Any] = Depends(LeadOrAbove),
) -> Dict[str, int]:
    with get_conn() as conn:
        ensure_schema(conn)
        cur = conn.execute(
            "DELETE FROM task_templates WHERE id = ?", (template_id,)
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Template not found")
        return {"deleted": template_id}


@router.post("/templates/{template_id}/apply", status_code=201)
def apply_template(
    template_id: int,
    payload: TemplateApplyPayload,
    _user: Dict[str, Any] = Depends(require_permissions("tasks.edit")),
) -> Dict[str, Any]:
    """Create a task from a template: title/description/points/priority/tags
    come from the template, the sprint from the body. The template checklist
    is appended to the description as markdown checkboxes (tasks have no
    checklist field). New task starts in todo with no assignees."""
    sprint = payload.sprint.strip()
    if not sprint:
        raise HTTPException(status_code=400, detail="Task sprint must not be blank")
    with get_conn() as conn:
        ensure_schema(conn)
        tpl = _get_template_or_404(conn, template_id)
        # D-M2 parity with task create: closed targets are rejected.
        require_target_sprint_open(conn, sprint)
        tags = _validate_tag_names(conn, tpl["tags"])
        _require_points_in_scale(conn, tpl["points"])
        title = tpl["title_prefix"].strip() or tpl["name"]
        description = tpl["description"]
        if tpl["checklist"]:
            items = "\n".join(f"- [ ] {item}" for item in tpl["checklist"])
            description = f"{description}\n\nChecklist:\n{items}" if description else f"Checklist:\n{items}"
        due_date = (date.today() + timedelta(days=7)).isoformat()
        created: Optional[Dict[str, Any]] = None
        for _ in range(CREATE_ID_MAX_ATTEMPTS):
            task_id = _next_task_id(conn)
            try:
                rank = _next_rank(conn, sprint, "todo")
                conn.execute(
                    """
                    INSERT INTO tasks
                        (id, title, description, due_date, status, priority, sprint, points, rank)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        task_id,
                        title,
                        description,
                        due_date,
                        "todo",
                        tpl["priority"],
                        sprint,
                        tpl["points"],
                        rank,
                    ),
                )
            except sqlite3.IntegrityError:
                continue
            for tag_name in tags:
                tag_row = conn.execute(
                    "SELECT id FROM tags WHERE name = ? COLLATE NOCASE", (tag_name,)
                ).fetchone()
                if tag_row:
                    conn.execute(
                        "INSERT OR IGNORE INTO task_tags (task_id, tag_id) VALUES (?, ?)",
                        (task_id, tag_row["id"]),
                    )
            # Fresh task: no assignees, no links — same shape as fetch_task.
            created = {
                "id": task_id,
                "title": title,
                "description": description,
                "assignees": [],
                "dueDate": due_date,
                "status": "todo",
                "priority": tpl["priority"],
                "sprint": sprint,
                "points": tpl["points"],
                "tags": sorted(tags, key=str.lower),
                "rank": rank,
                "parent": None,
                "subtasks": [],
                "related": [],
            }
            break
        if created is None:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Could not allocate a unique task id after "
                    f"{CREATE_ID_MAX_ATTEMPTS} attempts; please retry."
                ),
            )
    # Trail entry only after the insert committed (guarded; never breaks apply).
    log_activity(
        created["id"],
        actor=_user,
        action=ACTIVITY_ACTION_CREATED,
        new_value=created["title"],
    )
    return created
