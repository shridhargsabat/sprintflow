"""Epics endpoints for the SprintFlow API (P2 feature slice).

Self-contained by merge design: every epic query lives in this module behind
its own APIRouter + lazy ensure_schema. The ONLY shared imports are
get_conn/require_permissions plus read helpers — db.py, models.py,
routers/* and app.py are never touched here (the parent wires this router
into app.py at merge time).

Schema (lazy, idempotent):
- epics(id TEXT PK like E1/E2/E3, name UNIQUE, color NULL, goal NULL)
- tasks.epic_id TEXT NULL (PRAGMA-guarded ALTER for pre-epic DBs)

RBAC: any authenticated role reads; writes need sprints.manage (exactly
admin+lead); PATCH /tasks/{id}/epic needs tasks.edit.
"""
from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

import auth
import db

router = APIRouter(prefix="/api")

EPICS_TABLE_DDL = """
    CREATE TABLE IF NOT EXISTS epics (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        color TEXT NULL,
        goal TEXT NULL
    );
"""

EPIC_ID_MAX_ATTEMPTS = 3

EPIC_STATUSES = ("backlog", "todo", "in_progress", "in_review", "done")


class EpicCreatePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    color: Optional[str] = Field(default=None, max_length=40)
    goal: Optional[str] = Field(default=None, max_length=500)


class EpicUpdatePayload(BaseModel):
    name: Optional[str] = Field(default=None, max_length=120)
    color: Optional[str] = Field(default=None, max_length=40)
    goal: Optional[str] = Field(default=None, max_length=500)


class TaskEpicPayload(BaseModel):
    """Set/clear a task's epic. Accepts snake_case or camelCase keys."""

    model_config = {"populate_by_name": True}

    epic_id: Optional[str] = Field(default=None, alias="epicId", max_length=40)


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Lazily create the epics table + tasks.epic_id column (idempotent).

    Safe on fresh DBs (CREATE IF NOT EXISTS), already-migrated DBs
    (PRAGMA guard skips the ALTER), and legacy DBs whose tasks table
    predates epics (ALTER adds the nullable column, existing rows NULL).
    """
    conn.execute(EPICS_TABLE_DDL)
    tables = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    }
    if "tasks" in tables:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()]
        if "epic_id" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN epic_id TEXT NULL")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_epic ON tasks(epic_id)")


def next_epic_id(conn: sqlite3.Connection) -> str:
    """Next epic id (E1, E2, ...) via numeric max+1; skips odd ids."""
    max_num = 0
    for r in conn.execute("SELECT id FROM epics").fetchall():
        raw = str(r["id"] or "")
        if len(raw) > 1 and raw[0] in ("E", "e") and raw[1:].isdigit():
            num = int(raw[1:])
            if num > max_num:
                max_num = num
    return f"E{max_num + 1}"


def _task_count(conn: sqlite3.Connection, epic_id: str) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM tasks WHERE epic_id = ?", (epic_id,)
    ).fetchone()[0]


def _epic_shape(conn: sqlite3.Connection, row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "color": row["color"],
        "goal": row["goal"],
        "taskCount": _task_count(conn, row["id"]),
    }


def _get_epic_row(conn: sqlite3.Connection, epic_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM epics WHERE id = ?", (epic_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Epic not found")
    return row


def _clean_name(name: str) -> str:
    clean = name.strip()
    if not clean:
        raise HTTPException(status_code=400, detail="Epic name must not be blank")
    return clean


def _clean_nullable(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    clean = value.strip()
    return clean if clean else None


@router.get("/epics")
def list_epics(
    _user: Dict[str, Any] = Depends(auth.get_current_user),
) -> List[Dict[str, Any]]:
    with db.get_conn() as conn:
        ensure_schema(conn)
        rows = conn.execute("SELECT * FROM epics ORDER BY rowid ASC").fetchall()
        return [_epic_shape(conn, r) for r in rows]


@router.post("/epics", status_code=201)
def create_epic(
    payload: EpicCreatePayload,
    _user: Dict[str, Any] = Depends(auth.require_permissions("sprints.manage")),
) -> Dict[str, Any]:
    name = _clean_name(payload.name)
    color = _clean_nullable(payload.color)
    goal = _clean_nullable(payload.goal)
    with db.get_conn() as conn:
        ensure_schema(conn)
        dup = conn.execute(
            "SELECT 1 FROM epics WHERE name = ? COLLATE NOCASE", (name,)
        ).fetchone()
        if dup:
            raise HTTPException(status_code=409, detail=f"Epic already exists: {name}")
        created_id: Optional[str] = None
        for _ in range(EPIC_ID_MAX_ATTEMPTS):
            candidate = next_epic_id(conn)
            try:
                conn.execute(
                    "INSERT INTO epics (id, name, color, goal) VALUES (?, ?, ?, ?)",
                    (candidate, name, color, goal),
                )
            except sqlite3.IntegrityError:
                # Re-check: a name clash (concurrent create) is a 409, an
                # id-only collision retries with a recomputed id.
                clash = conn.execute(
                    "SELECT id FROM epics WHERE name = ? COLLATE NOCASE", (name,)
                ).fetchone()
                if clash:
                    raise HTTPException(
                        status_code=409, detail=f"Epic already exists: {name}"
                    )
                continue
            created_id = candidate
            break
        if created_id is None:
            raise HTTPException(
                status_code=503,
                detail="Could not allocate a unique epic id; please retry.",
            )
        return _epic_shape(conn, _get_epic_row(conn, created_id))


@router.get("/epics/{epic_id}")
def get_epic(
    epic_id: str,
    _user: Dict[str, Any] = Depends(auth.get_current_user),
) -> Dict[str, Any]:
    with db.get_conn() as conn:
        ensure_schema(conn)
        return _epic_shape(conn, _get_epic_row(conn, epic_id))


@router.put("/epics/{epic_id}")
def update_epic(
    epic_id: str,
    payload: EpicUpdatePayload,
    _user: Dict[str, Any] = Depends(auth.require_permissions("sprints.manage")),
) -> Dict[str, Any]:
    with db.get_conn() as conn:
        ensure_schema(conn)
        existing = _get_epic_row(conn, epic_id)
        new_name = existing["name"]
        new_color = existing["color"]
        new_goal = existing["goal"]
        if payload.name is not None:
            candidate = _clean_name(payload.name)
            clash = conn.execute(
                "SELECT id FROM epics WHERE name = ? COLLATE NOCASE AND id != ?",
                (candidate, epic_id),
            ).fetchone()
            if clash:
                raise HTTPException(
                    status_code=409, detail=f"Epic already exists: {candidate}"
                )
            new_name = candidate
        if payload.color is not None:
            new_color = _clean_nullable(payload.color)
        if payload.goal is not None:
            new_goal = _clean_nullable(payload.goal)
        try:
            conn.execute(
                "UPDATE epics SET name = ?, color = ?, goal = ? WHERE id = ?",
                (new_name, new_color, new_goal, epic_id),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(
                status_code=409, detail=f"Epic already exists: {new_name}"
            )
        return _epic_shape(conn, _get_epic_row(conn, epic_id))


@router.delete("/epics/{epic_id}")
def delete_epic(
    epic_id: str,
    _user: Dict[str, Any] = Depends(auth.require_permissions("sprints.manage")),
) -> Dict[str, str]:
    with db.get_conn() as conn:
        ensure_schema(conn)
        _get_epic_row(conn, epic_id)  # 404 when unknown
        # Unlink first: deleting an epic never orphans or deletes tasks.
        conn.execute("UPDATE tasks SET epic_id = NULL WHERE epic_id = ?", (epic_id,))
        conn.execute("DELETE FROM epics WHERE id = ?", (epic_id,))
        return {"deleted": epic_id}


@router.get("/epics/{epic_id}/progress")
def get_epic_progress(
    epic_id: str,
    _user: Dict[str, Any] = Depends(auth.get_current_user),
) -> Dict[str, Any]:
    with db.get_conn() as conn:
        ensure_schema(conn)
        epic_row = _get_epic_row(conn, epic_id)  # 404 when unknown
        counts: Dict[str, int] = {s: 0 for s in EPIC_STATUSES}
        points_done = 0
        points_total = 0
        task_ids: List[str] = []
        for r in conn.execute(
            "SELECT id, status, points FROM tasks WHERE epic_id = ? ORDER BY id ASC",
            (epic_id,),
        ).fetchall():
            task_ids.append(r["id"])
            if r["status"] in counts:
                counts[r["status"]] += 1
            pts = int(r["points"] or 0)
            points_total += pts
            if r["status"] == "done":
                points_done += pts
        return {
            "epic_id": epic_id,
            "epic": _epic_shape(conn, epic_row),
            "counts": counts,
            "tasks_total": len(task_ids),
            "points_done": points_done,
            "points_total": points_total,
            # Lets the board filter client-side without a task-schema change.
            "task_ids": task_ids,
        }


@router.get("/tasks/{task_id}/epic")
def get_task_epic(
    task_id: str,
    _user: Dict[str, Any] = Depends(auth.get_current_user),
) -> Dict[str, Any]:
    with db.get_conn() as conn:
        ensure_schema(conn)
        row = conn.execute(
            "SELECT epic_id FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Task not found")
        epic_id = row["epic_id"]
        epic = None
        if epic_id is not None:
            found = conn.execute(
                "SELECT * FROM epics WHERE id = ?", (epic_id,)
            ).fetchone()
            if found is not None:
                epic = _epic_shape(conn, found)
            else:
                epic_id = None  # dangling ref: ghost-free null
        return {"task_id": task_id, "epic_id": epic_id, "epic": epic}


@router.patch("/tasks/{task_id}/epic")
def set_task_epic(
    task_id: str,
    payload: TaskEpicPayload,
    user: Dict[str, Any] = Depends(auth.require_permissions("tasks.edit")),
) -> Dict[str, Any]:
    raw = payload.epic_id
    new_epic_id: Optional[str] = None
    if raw is not None:
        clean = raw.strip()
        if not clean:
            raise HTTPException(status_code=400, detail="epic_id must not be blank")
        new_epic_id = clean
    with db.get_conn() as conn:
        ensure_schema(conn)
        old = conn.execute(
            "SELECT epic_id FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
        if old is None:
            raise HTTPException(status_code=404, detail="Task not found")
        epic = None
        if new_epic_id is not None:
            found = conn.execute(
                "SELECT * FROM epics WHERE id = ?", (new_epic_id,)
            ).fetchone()
            if found is None:
                raise HTTPException(status_code=404, detail="Epic not found")
            epic = _epic_shape(conn, found)
        conn.execute(
            "UPDATE tasks SET epic_id = ?, updated_at = datetime('now') WHERE id = ?",
            (new_epic_id, task_id),
        )
        old_value = old["epic_id"]
    if old_value != new_epic_id:
        db.log_activity(
            task_id,
            actor=user,
            action=db.ACTIVITY_ACTION_UPDATED,
            field="epic",
            old_value=old_value,
            new_value=new_epic_id,
        )
    return {"task_id": task_id, "epic_id": new_epic_id, "epic": epic}
