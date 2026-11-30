"""Recurring task templates for the SprintFlow API (self-contained).

Owns its APIRouter plus its own lazy schema: every endpoint calls
ensure_schema() first (cheap CREATE TABLE IF NOT EXISTS), so no change to
db.init_db / app lifespan wiring is needed beyond including the router.

Cadence semantics (weekday is 0=Mon..6=Sun for weekly/biweekly, and
day-of-month 1..31 for monthly):
- weekly: spawn when today.weekday() matches
- biweekly: weekday match AND even ISO week number
- monthly: today's day matches, clamped to the month length (a 31st
  template spawns on Feb 28/29 and Apr 30)

Spawn targets the ACTIVE sprint (404 when none exists) and is idempotent
per template per day via last_spawned. GET /api/recurring also runs a
best-effort spawn pass so no cron/scheduler is required.
"""
from __future__ import annotations

import calendar
import json
import sqlite3
from datetime import date
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator

import auth
import db
from models import AssigneeInput, PriorityType

router = APIRouter(prefix="/api")

CadenceType = Literal["weekly", "biweekly", "monthly"]

RECURRING_DDL = """
CREATE TABLE IF NOT EXISTS recurring_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    points INTEGER NOT NULL DEFAULT 3,
    priority TEXT NOT NULL DEFAULT 'medium'
        CHECK(priority IN ('critical', 'high', 'medium', 'low')),
    assignees TEXT NOT NULL DEFAULT '[]',
    tags TEXT NOT NULL DEFAULT '[]',
    cadence TEXT NOT NULL
        CHECK(cadence IN ('weekly', 'biweekly', 'monthly')),
    weekday INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    last_spawned TEXT NULL
);
"""

# Bounded id-collision retries for concurrent spawns (mirrors H1 in tasks.py:
# db.next_task_id is SELECT-max+1, so two creators can collide on one DEV-*).
_SPAWN_ID_MAX_ATTEMPTS = 3


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Lazily create the recurring_templates table (idempotent)."""
    conn.execute(RECURRING_DDL)


def is_due_for_date(cadence: str, weekday: int, today: date) -> bool:
    """Pure cadence check: is a template due on `today`?

    weekday is 0=Mon..6=Sun for weekly/biweekly, day-of-month (1..31)
    for monthly (clamped to the month's last day).
    """
    if cadence in ("weekly", "biweekly"):
        if today.weekday() != weekday:
            return False
        if cadence == "biweekly":
            return today.isocalendar()[1] % 2 == 0
        return True
    if cadence == "monthly":
        last_day = calendar.monthrange(today.year, today.month)[1]
        return today.day == min(weekday, last_day)
    return False


class RecurringPayload(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(default="", max_length=10000)
    points: int = Field(default=3, ge=1, le=50)
    priority: PriorityType = "medium"
    assignees: Optional[List[AssigneeInput]] = None
    tags: Optional[List[str]] = None
    cadence: CadenceType
    # weekly/biweekly: 0=Mon..6=Sun; monthly: day-of-month 1..31.
    weekday: int
    active: bool = True

    @model_validator(mode="after")
    def _check_weekday_range(self) -> "RecurringPayload":
        if self.cadence == "monthly":
            if not 1 <= self.weekday <= 31:
                raise ValueError("weekday must be 1-31 (day-of-month) for monthly cadence")
        elif not 0 <= self.weekday <= 6:
            raise ValueError("weekday must be 0-6 (Mon-Sun) for weekly/biweekly cadence")
        return self


def _row_to_template(row: sqlite3.Row) -> Dict[str, Any]:
    try:
        assignees = json.loads(row["assignees"] or "[]")
    except (ValueError, TypeError):
        assignees = []
    try:
        tags = json.loads(row["tags"] or "[]")
    except (ValueError, TypeError):
        tags = []
    return {
        "id": row["id"],
        "title": row["title"],
        "description": row["description"],
        "points": row["points"],
        "priority": row["priority"],
        "assignees": assignees,
        "tags": tags,
        "cadence": row["cadence"],
        "weekday": row["weekday"],
        "active": bool(row["active"]),
        "lastSpawned": row["last_spawned"],
    }


def _require_points_in_scale(conn: sqlite3.Connection, points: int) -> None:
    """Template points must be offered options (mirrors the tasks router)."""
    scale = db.get_points_scale(conn)
    if points not in scale:
        raise HTTPException(
            status_code=400,
            detail=f"Points {points} is not in the configured scale {scale}",
        )


def _validated_template_fields(
    conn: sqlite3.Connection, payload: RecurringPayload
) -> Dict[str, Any]:
    """Strict validation shared by create/update (400/422 on bad input)."""
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Template title must not be blank")
    _require_points_in_scale(conn, payload.points)
    normalized = db.validate_assignees(conn, payload.assignees)
    canonical_tags = db.validate_tags(conn, payload.tags)
    return {
        "title": title,
        "description": (payload.description or "").strip(),
        "points": payload.points,
        "priority": payload.priority,
        "assignees_json": json.dumps(
            [{"type": kind, "id": ident} for kind, ident in normalized]
        ),
        "tags_json": json.dumps(canonical_tags),
        "cadence": payload.cadence,
        "weekday": payload.weekday,
        "active": 1 if payload.active else 0,
    }


def _lenient_spawn_refs(
    conn: sqlite3.Connection, template: sqlite3.Row
) -> tuple[List[tuple], List[str]]:
    """Resolve stored assignees/tags, silently dropping stale refs.

    Members/users/tags deleted after the template was saved must never
    break a spawn (fail-soft); strict validation happens at template
    write time instead.
    """
    try:
        stored_assignees = json.loads(template["assignees"] or "[]")
    except (ValueError, TypeError):
        stored_assignees = []
    try:
        stored_tags = json.loads(template["tags"] or "[]")
    except (ValueError, TypeError):
        stored_tags = []
    normalized: List[tuple] = []
    if isinstance(stored_assignees, list):
        for entry in stored_assignees:
            if not isinstance(entry, dict):
                continue
            kind, raw_id = entry.get("type"), entry.get("id")
            if kind == "member" and raw_id is not None:
                member_id = str(raw_id).strip()
                if member_id and (
                    conn.execute(
                        "SELECT 1 FROM team_members WHERE id = ?", (member_id,)
                    ).fetchone()
                    is not None
                ):
                    normalized.append(("member", member_id))
            elif kind == "user":
                user_id = db.parse_user_id(raw_id)
                if user_id is not None and (
                    conn.execute(
                        "SELECT 1 FROM users WHERE id = ?", (user_id,)
                    ).fetchone()
                    is not None
                ):
                    normalized.append(("user", user_id))
    # Dedupe order-preserving (mirrors db.validate_assignees).
    seen = set()
    deduped = [k for k in normalized if not (k in seen or seen.add(k))]
    tags: List[str] = []
    if isinstance(stored_tags, list):
        for name in stored_tags:
            if not isinstance(name, str):
                continue
            row = conn.execute(
                "SELECT name FROM tags WHERE name = ? COLLATE NOCASE", (name.strip(),)
            ).fetchone()
            if row is not None and row["name"].lower() not in {t.lower() for t in tags}:
                tags.append(row["name"])
    return deduped, tags


def _spawn_task(
    conn: sqlite3.Connection,
    template: sqlite3.Row,
    sprint_id: str,
    today: date,
) -> Dict[str, Any]:
    """Insert one task instance for a due template (id-collision retries)."""
    assignees, tags = _lenient_spawn_refs(conn, template)
    created: Optional[Dict[str, Any]] = None
    for _ in range(_SPAWN_ID_MAX_ATTEMPTS):
        task_id = db.next_task_id(conn)
        try:
            rank = db.next_rank_in_bucket(conn, sprint_id, "todo")
            conn.execute(
                """
                INSERT INTO tasks
                    (id, title, description, due_date, status, priority, sprint, points, rank)
                VALUES (?, ?, ?, ?, 'todo', ?, ?, ?, ?)
                """,
                (
                    task_id,
                    template["title"],
                    template["description"] or "",
                    today.isoformat(),
                    template["priority"],
                    sprint_id,
                    template["points"],
                    rank,
                ),
            )
        except sqlite3.IntegrityError:
            continue
        db.set_task_assignees(conn, task_id, assignees)
        db.set_task_tags(conn, task_id, tags)
        created = db.fetch_task(conn, task_id)
        break
    if created is None:
        raise HTTPException(
            status_code=503,
            detail=(
                "Could not allocate a unique task id after "
                f"{_SPAWN_ID_MAX_ATTEMPTS} attempts; please retry."
            ),
        )
    return created


def run_spawn(
    conn: sqlite3.Connection, today: date
) -> tuple[str, List[Dict[str, Any]]]:
    """Spawn due templates into the active sprint.

    Returns (active_sprint_id, spawned_tasks). 404 when no sprint is
    active. Idempotent per template per day (last_spawned guard).
    """
    ensure_schema(conn)
    active = conn.execute(
        "SELECT id FROM sprints WHERE status = 'active' LIMIT 1"
    ).fetchone()
    if active is None:
        raise HTTPException(status_code=404, detail="No active sprint")
    sprint_id = str(active["id"])
    templates = conn.execute(
        "SELECT * FROM recurring_templates WHERE active = 1 ORDER BY id ASC"
    ).fetchall()
    spawned: List[Dict[str, Any]] = []
    for template in templates:
        if template["last_spawned"] == today.isoformat():
            continue  # already spawned today
        if not is_due_for_date(template["cadence"], template["weekday"], today):
            continue
        spawned.append(_spawn_task(conn, template, sprint_id, today))
        conn.execute(
            "UPDATE recurring_templates SET last_spawned = ? WHERE id = ?",
            (today.isoformat(), template["id"]),
        )
    return sprint_id, spawned


def _lead() -> Any:
    # Lead+ write gate: sprints.manage is held by admin + lead only
    # (members/viewers lack it), matching "lead+ for write".
    return Depends(auth.require_permissions("sprints.manage"))


@router.get("/recurring")
def list_recurring(
    _user: Dict[str, Any] = Depends(auth.get_current_user),
) -> List[Dict[str, Any]]:
    with db.get_conn() as conn:
        ensure_schema(conn)
        # Opportunistic auto-spawn (no cron needed): best-effort and
        # idempotent — never breaks the read (no active sprint, etc.).
        try:
            run_spawn(conn, date.today())
        except Exception:
            pass
        rows = conn.execute(
            "SELECT * FROM recurring_templates ORDER BY id ASC"
        ).fetchall()
        return [_row_to_template(r) for r in rows]


@router.post("/recurring/spawn")
def spawn_recurring(
    user: Dict[str, Any] = _lead(),
) -> Dict[str, Any]:
    with db.get_conn() as conn:
        sprint_id, spawned = run_spawn(conn, date.today())
    for task in spawned:
        db.log_activity(
            task["id"],
            actor=user,
            action=db.ACTIVITY_ACTION_CREATED,
            new_value=task["title"],
        )
    return {"sprint": sprint_id, "spawned": spawned, "count": len(spawned)}


@router.post("/recurring", status_code=201)
def create_recurring(
    payload: RecurringPayload,
    _user: Dict[str, Any] = _lead(),
) -> Dict[str, Any]:
    with db.get_conn() as conn:
        ensure_schema(conn)
        fields = _validated_template_fields(conn, payload)
        cur = conn.execute(
            """
            INSERT INTO recurring_templates
                (title, description, points, priority, assignees, tags,
                 cadence, weekday, active, last_spawned)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
            """,
            (
                fields["title"],
                fields["description"],
                fields["points"],
                fields["priority"],
                fields["assignees_json"],
                fields["tags_json"],
                fields["cadence"],
                fields["weekday"],
                fields["active"],
            ),
        )
        row = conn.execute(
            "SELECT * FROM recurring_templates WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
        return _row_to_template(row)


@router.get("/recurring/{template_id}")
def get_recurring(
    template_id: int,
    _user: Dict[str, Any] = Depends(auth.get_current_user),
) -> Dict[str, Any]:
    with db.get_conn() as conn:
        ensure_schema(conn)
        row = conn.execute(
            "SELECT * FROM recurring_templates WHERE id = ?", (template_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Recurring template not found")
        return _row_to_template(row)


@router.put("/recurring/{template_id}")
def update_recurring(
    template_id: int,
    payload: RecurringPayload,
    _user: Dict[str, Any] = _lead(),
) -> Dict[str, Any]:
    with db.get_conn() as conn:
        ensure_schema(conn)
        existing = conn.execute(
            "SELECT id FROM recurring_templates WHERE id = ?", (template_id,)
        ).fetchone()
        if existing is None:
            raise HTTPException(status_code=404, detail="Recurring template not found")
        fields = _validated_template_fields(conn, payload)
        conn.execute(
            """
            UPDATE recurring_templates
            SET title = ?, description = ?, points = ?, priority = ?,
                assignees = ?, tags = ?, cadence = ?, weekday = ?, active = ?
            WHERE id = ?
            """,
            (
                fields["title"],
                fields["description"],
                fields["points"],
                fields["priority"],
                fields["assignees_json"],
                fields["tags_json"],
                fields["cadence"],
                fields["weekday"],
                fields["active"],
                template_id,
            ),
        )
        row = conn.execute(
            "SELECT * FROM recurring_templates WHERE id = ?", (template_id,)
        ).fetchone()
        return _row_to_template(row)


@router.delete("/recurring/{template_id}")
def delete_recurring(
    template_id: int,
    _user: Dict[str, Any] = _lead(),
) -> Dict[str, int]:
    with db.get_conn() as conn:
        ensure_schema(conn)
        cur = conn.execute(
            "DELETE FROM recurring_templates WHERE id = ?", (template_id,)
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Recurring template not found")
        return {"deleted": template_id}
