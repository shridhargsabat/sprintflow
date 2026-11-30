"""Time tracking endpoints (P2): per-task time entries + per-sprint totals.

Self-contained by merge convention: the ONLY backend modules this file
imports are `db.get_conn` and `auth.require_permissions`. It owns its own
APIRouter (wired into the app by the parent — this file must not touch
app.py) and its own lazy ensure_schema(): every endpoint creates the
table on first use, so no startup migration or db.py change is needed.

Endpoints:
  GET  /api/tasks/{task_id}/time            list entries, oldest first
  POST /api/tasks/{task_id}/time            log an entry (tasks.edit)
  DELETE /api/tasks/{task_id}/time/{entry_id}  owner or lead+ removes it
  GET  /api/sprints/{sprint_id}/time-totals  per-task + total minutes
"""
from __future__ import annotations

import sqlite3
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from auth import require_permissions
from db import get_conn

router = APIRouter(prefix="/api")

TIME_ENTRY_MAX_NOTE = 280
TIME_ENTRY_MIN_MINUTES = 1
TIME_ENTRY_MAX_MINUTES = 1440

# user_id deliberately has NO foreign key (task_comments.author_id pattern):
# a deleted user renders as 'Unknown' instead of losing the logged time.
# task_id cascades so deleting a task (or a board reset) removes its entries.
TIME_ENTRIES_DDL = """
    CREATE TABLE IF NOT EXISTS time_entries (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
        user_id INTEGER NOT NULL,
        minutes INTEGER NOT NULL,
        note TEXT NOT NULL DEFAULT '',
        logged_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE INDEX IF NOT EXISTS idx_time_entries_task
        ON time_entries(task_id, id ASC);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Lazily create the time_entries table (idempotent)."""
    conn.executescript(TIME_ENTRIES_DDL)


class TimeEntryPayload(BaseModel):
    minutes: int = Field(
        ..., ge=TIME_ENTRY_MIN_MINUTES, le=TIME_ENTRY_MAX_MINUTES
    )
    note: str = Field(default="", max_length=TIME_ENTRY_MAX_NOTE)

    @field_validator("note")
    @classmethod
    def _strip_note(cls, value: str) -> str:
        # Strip only; blank notes are allowed (the note is optional).
        # Runs after max_length, so over-long input still 422s.
        return value.strip()


ENTRY_SELECT = """
    SELECT e.id, e.task_id, e.user_id, e.minutes, e.note, e.logged_at,
           u.name AS user_name, u.email AS user_email
    FROM time_entries e
    LEFT JOIN users u ON u.id = e.user_id
"""


def _row_to_entry(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "taskId": row["task_id"],
        "userId": row["user_id"],
        "user": row["user_name"] if row["user_name"] is not None else "Unknown",
        "userEmail": row["user_email"] if row["user_email"] is not None else "",
        "minutes": row["minutes"],
        "note": row["note"],
        "loggedAt": row["logged_at"],
    }


def _require_task(conn: sqlite3.Connection, task_id: str) -> None:
    exists = conn.execute(
        "SELECT 1 FROM tasks WHERE id = ?", (task_id,)
    ).fetchone()
    if exists is None:
        raise HTTPException(status_code=404, detail="Task not found")


@router.get("/tasks/{task_id}/time")
def list_time_entries(
    task_id: str,
    _user: Dict[str, Any] = Depends(require_permissions("tasks.view")),
) -> List[Dict[str, Any]]:
    """A task's time entries, oldest first (newest last). Empty when none."""
    with get_conn() as conn:
        ensure_schema(conn)
        _require_task(conn, task_id)
        rows = conn.execute(
            ENTRY_SELECT + "WHERE e.task_id = ? ORDER BY e.id ASC",
            (task_id,),
        ).fetchall()
        return [_row_to_entry(r) for r in rows]


@router.post("/tasks/{task_id}/time", status_code=201)
def log_time_entry(
    task_id: str,
    payload: TimeEntryPayload,
    user: Dict[str, Any] = Depends(require_permissions("tasks.edit")),
) -> Dict[str, Any]:
    """Log minutes on a task. Range/note violations 422 via the model."""
    with get_conn() as conn:
        ensure_schema(conn)
        _require_task(conn, task_id)
        cur = conn.execute(
            "INSERT INTO time_entries (task_id, user_id, minutes, note) "
            "VALUES (?, ?, ?, ?)",
            (task_id, user["id"], payload.minutes, payload.note),
        )
        row = conn.execute(
            ENTRY_SELECT + "WHERE e.id = ?", (cur.lastrowid,)
        ).fetchone()
        # L13-style guard: a concurrent reset could have wiped the row —
        # fail loudly (503) rather than TypeErroring into a 500.
        if row is None:
            raise HTTPException(
                status_code=503,
                detail="Time entry was lost to a concurrent reset; please retry",
            )
        return _row_to_entry(row)


@router.delete("/tasks/{task_id}/time/{entry_id}")
def delete_time_entry(
    task_id: str,
    entry_id: int,
    user: Dict[str, Any] = Depends(require_permissions("tasks.view")),
) -> Dict[str, int]:
    """Remove a time entry: the owner, or a lead/admin, may delete it."""
    with get_conn() as conn:
        ensure_schema(conn)
        _require_task(conn, task_id)
        row = conn.execute(
            "SELECT id, user_id FROM time_entries "
            "WHERE id = ? AND task_id = ?",
            (entry_id, task_id),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Time entry not found")
        if row["user_id"] != user["id"] and user["role"] not in ("admin", "lead"):
            raise HTTPException(
                status_code=403,
                detail="Only the owner or a lead+ can delete this time entry",
            )
        conn.execute("DELETE FROM time_entries WHERE id = ?", (entry_id,))
        return {"deleted": entry_id}


@router.get("/sprints/{sprint_id}/time-totals")
def get_sprint_time_totals(
    sprint_id: str,
    _user: Dict[str, Any] = Depends(require_permissions("sprints.view")),
) -> Dict[str, Any]:
    """Per-task + total logged minutes for a sprint (tasks with no logged
    time are omitted; tasks log against the sprint they are CURRENTLY in)."""
    with get_conn() as conn:
        ensure_schema(conn)
        sprint = conn.execute(
            "SELECT id FROM sprints WHERE id = ?", (sprint_id,)
        ).fetchone()
        if sprint is None:
            raise HTTPException(status_code=404, detail="Sprint not found")
        rows = conn.execute(
            "SELECT t.id AS task_id, COALESCE(SUM(e.minutes), 0) AS minutes, "
            "COUNT(e.id) AS entries "
            "FROM tasks t LEFT JOIN time_entries e ON e.task_id = t.id "
            "WHERE t.sprint = ? GROUP BY t.id HAVING COUNT(e.id) > 0 "
            "ORDER BY t.id ASC",
            (sprint_id,),
        ).fetchall()
        tasks = [
            {
                "taskId": r["task_id"],
                "minutes": int(r["minutes"]),
                "entries": int(r["entries"]),
            }
            for r in rows
        ]
        return {
            "sprint": sprint_id,
            "totalMinutes": sum(t["minutes"] for t in tasks),
            "tasks": tasks,
        }
