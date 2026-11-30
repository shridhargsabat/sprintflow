"""Read-only in-app notifications derived from the task_activity trail.

GET /api/notifications — no new tables, no write hooks. Events are derived
purely from task_activity rows (plus task_comments rows when that sibling
table exists — guarded by a sqlite_master check) for tasks currently
touching the caller (assignee match by user id / linked member / email).

Kinds: 'assigned' (assignees-field updates), 'status' (status updates),
'commented' (task_comments rows). Newest-first, LIMIT 50. Read-state is
tracked client-side (localStorage lastSeen) — the server keeps no state.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query

import auth
import db

router = APIRouter(prefix="/api")

NOTIFICATIONS_LIMIT = 50


def _normalize_since(raw: Optional[str]) -> Optional[str]:
    """Normalize ?since= to a SQLite-comparable 'YYYY-MM-DD HH:MM:SS' stamp.

    Accepts ISO ('2026-11-30T10:00:00', optional millis/Z/offset), plain
    SQLite stamps, or date-only values. Aware values are converted to UTC
    (the trail stores UTC); garbage degrades to None (no filtering) rather
    than ever 422ing — clients poll with evolving timestamps.
    """
    if raw is None or not str(raw).strip():
        return None
    text = str(raw).strip()
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00").replace("z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def _user_task_ids(
    conn: sqlite3.Connection, user_id: int, user_email: str
) -> List[str]:
    """Tasks currently touching the caller: direct user assignee, assignee
    via a linked team member, or email match (case-insensitive)."""
    rows = conn.execute(
        """
        SELECT DISTINCT ta.task_id FROM task_assignees ta
        LEFT JOIN team_members m ON m.id = ta.member_id
        LEFT JOIN users u ON u.id = ta.user_id
        WHERE ta.user_id = ?
           OR m.user_id = ?
           OR LOWER(u.email) = LOWER(?)
        """,
        (user_id, user_id, user_email or ""),
    ).fetchall()
    return [str(r[0]) for r in rows]


def _activity_items(
    conn: sqlite3.Connection, task_ids: List[str], since: Optional[str]
) -> List[Dict[str, Any]]:
    """Assigned/status events from the activity trail (LEFT JOIN tasks so a
    deleted task still yields its trail with title=None)."""
    placeholders = ",".join("?" for _ in task_ids)
    params: List[Any] = list(task_ids)
    since_clause = ""
    if since is not None:
        since_clause = "AND a.created_at > ?"
        params.append(since)
    params.append(NOTIFICATIONS_LIMIT)
    rows = conn.execute(
        f"""
        SELECT a.id, a.task_id, a.actor_name, a.action, a.field,
               a.old_value, a.new_value, a.created_at,
               t.title AS task_title
        FROM task_activity a
        LEFT JOIN tasks t ON t.id = a.task_id
        WHERE a.task_id IN ({placeholders})
          AND a.action = 'updated' AND a.field IN ('assignees', 'status')
          {since_clause}
        ORDER BY a.created_at DESC, a.id DESC
        LIMIT ?
        """,
        params,
    ).fetchall()
    items: List[Dict[str, Any]] = []
    for r in rows:
        actor = (r["actor_name"] or "").strip() or "Someone"
        task_id = str(r["task_id"])
        title = r["task_title"] or task_id
        if r["field"] == "assignees":
            kind = "assigned"
            text = f"{actor} assigned you to {task_id} · {title}"
        else:
            kind = "status"
            text = (
                f"{actor} moved {task_id} · {title} "
                f"from {r['old_value']} to {r['new_value']}"
            )
        items.append(
            {
                "id": r["id"],
                "task_id": task_id,
                "kind": kind,
                "text": text,
                "created_at": r["created_at"],
                "task_title": r["task_title"],
                "actor": r["actor_name"],
            }
        )
    return items


def _pick_column(cols: set, *candidates: str) -> Optional[str]:
    for c in candidates:
        if c in cols:
            return c
    return None


def _comment_items(
    conn: sqlite3.Connection, task_ids: List[str], since: Optional[str]
) -> List[Dict[str, Any]]:
    """Commented events from the sibling task_comments table.

    Fully defensive: missing table, or a schema without a recognizable
    task-id / timestamp column, yields [] (never 500s) so this endpoint
    works identically before and after the comments feature lands.
    """
    if not _table_exists(conn, "task_comments"):
        return []
    cols = {r[1] for r in conn.execute("PRAGMA table_info(task_comments)").fetchall()}
    task_col = _pick_column(cols, "task_id", "taskId")
    created_col = _pick_column(cols, "created_at", "createdAt")
    if task_col is None or created_col is None:
        return []
    id_col = _pick_column(cols, "id", "rowid") or "rowid"
    author_col = _pick_column(
        cols, "author_name", "actor_name", "author", "name", "actor"
    )
    body_col = _pick_column(cols, "body", "text", "comment", "content", "message")
    placeholders = ",".join("?" for _ in task_ids)
    params: List[Any] = list(task_ids)
    since_clause = ""
    if since is not None:
        since_clause = f"AND c.{created_col} > ?"
        params.append(since)
    params.append(NOTIFICATIONS_LIMIT)
    author_sel = f"c.{author_col}" if author_col else "''"
    body_sel = f"c.{body_col}" if body_col else "''"
    try:
        rows = conn.execute(
            f"""
            SELECT c.{id_col} AS cid, c.{task_col} AS ctask,
                   {author_sel} AS cauthor, {body_sel} AS cbody,
                   c.{created_col} AS ccreated, t.title AS task_title
            FROM task_comments c
            LEFT JOIN tasks t ON t.id = c.{task_col}
            WHERE c.{task_col} IN ({placeholders})
              {since_clause}
            ORDER BY c.{created_col} DESC, c.{id_col} DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
    except sqlite3.Error:
        return []
    items: List[Dict[str, Any]] = []
    for r in rows:
        author = (str(r["cauthor"] or "").strip()) or "Someone"
        task_id = str(r["ctask"])
        title = r["task_title"] or task_id
        snippet = str(r["cbody"] or "").strip().replace("\n", " ")
        if len(snippet) > 80:
            snippet = snippet[:77] + "…"
        text = f"{author} commented on {task_id} · {title}"
        if snippet:
            text += f": {snippet}"
        items.append(
            {
                # Prefixed so comment ids can never collide with activity ids.
                "id": f"c-{r['cid']}",
                "task_id": task_id,
                "kind": "commented",
                "text": text,
                "created_at": r["ccreated"],
                "task_title": r["task_title"],
                "actor": r["cauthor"],
            }
        )
    return items


@router.get("/notifications")
def get_notifications(
    since: Optional[str] = Query(default=None),
    user: Dict[str, Any] = Depends(auth.get_current_user),
) -> List[Dict[str, Any]]:
    """Current user's notification feed, newest-first, max 50 items.

    Auth: any role (401 when anonymous). Optional ?since=ISO returns only
    items strictly newer than the given timestamp.
    """
    stamp = _normalize_since(since)
    with db.get_conn() as conn:
        conn.executescript(db.TASK_ACTIVITY_DDL)
        task_ids = _user_task_ids(conn, int(user["id"]), str(user.get("email") or ""))
        if not task_ids:
            return []
        items = _activity_items(conn, task_ids, stamp) + _comment_items(
            conn, task_ids, stamp
        )
    # Merge the two sources newest-first (created_at stamps are mutually
    # comparable UTC 'YYYY-MM-DD HH:MM:SS'; id string breaks second-ties).
    items.sort(key=lambda i: (str(i["created_at"]), str(i["id"])), reverse=True)
    return items[:NOTIFICATIONS_LIMIT]
