"""GitHub integration for SprintFlow: manual task<->PR links + merge webhook.

Isolation: this module owns its own table (task_pr_links) created lazily via
ensure_schema(), and imports (never modifies) shared helpers from db/auth.
Wired into the app by the parent (app.include_router(router)).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import sqlite3
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

import auth
import db

logger = logging.getLogger("sprintflow.githubint")

router = APIRouter(prefix="/api")

WEBHOOK_SECRET_ENV = "SPRINTFLOW_GITHUB_WEBHOOK_SECRET"
SIGNATURE_HEADER = "x-hub-signature-256"
EVENT_HEADER = "x-github-event"

# owner/name: 1+ chars each of letters, digits, dot, dash, underscore.
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

TASK_PR_LINKS_DDL = """
CREATE TABLE IF NOT EXISTS task_pr_links (
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    repo TEXT NOT NULL,
    pr_number INTEGER NOT NULL,
    url TEXT NOT NULL,
    UNIQUE (task_id, repo, pr_number)
);
CREATE INDEX IF NOT EXISTS idx_task_pr_links_repo_pr
    ON task_pr_links(repo, pr_number);
CREATE INDEX IF NOT EXISTS idx_task_pr_links_task ON task_pr_links(task_id);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Create the task_pr_links table if it does not exist (lazy, idempotent)."""
    conn.executescript(TASK_PR_LINKS_DDL)


class PRLinkPayload(BaseModel):
    repo: Any = None
    number: Any = None


def _validate_repo(repo: Any) -> str:
    if not isinstance(repo, str) or not REPO_RE.match(repo.strip()):
        raise HTTPException(
            status_code=400,
            detail="Invalid repo: expected 'owner/name' (letters, digits, '.', '-', '_')",
        )
    return repo.strip()


def _validate_number(number: Any) -> int:
    if isinstance(number, bool):
        raise HTTPException(status_code=400, detail="Invalid pr number: must be a positive integer")
    if isinstance(number, float):
        raise HTTPException(status_code=400, detail="Invalid pr number: must be a positive integer")
    if isinstance(number, str):
        if not re.fullmatch(r"\s*\d+\s*", number):
            raise HTTPException(status_code=400, detail="Invalid pr number: must be a positive integer")
        number = int(number)
    if not isinstance(number, int) or number < 1:
        raise HTTPException(status_code=400, detail="Invalid pr number: must be a positive integer")
    return number


def _pr_url(repo: str, number: int) -> str:
    return f"https://github.com/{repo}/pull/{number}"


def _require_task(conn: sqlite3.Connection, task_id: str) -> None:
    row = conn.execute("SELECT 1 FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Task not found")


def _row_to_link(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "task_id": row["task_id"],
        "repo": row["repo"],
        "number": int(row["pr_number"]),
        "url": row["url"],
    }


@router.get("/tasks/{task_id}/prs")
def list_task_prs(
    task_id: str,
    _user: Dict[str, Any] = Depends(auth.get_current_user),
) -> List[Dict[str, Any]]:
    """List PR links for a task (any authenticated role; 404 on unknown task)."""
    with db.get_conn() as conn:
        ensure_schema(conn)
        _require_task(conn, task_id)
        rows = conn.execute(
            "SELECT task_id, repo, pr_number, url FROM task_pr_links "
            "WHERE task_id = ? ORDER BY repo ASC, pr_number ASC",
            (task_id,),
        ).fetchall()
        return [_row_to_link(r) for r in rows]


@router.post("/tasks/{task_id}/prs", status_code=201)
def link_task_pr(
    task_id: str,
    payload: PRLinkPayload,
    _user: Dict[str, Any] = Depends(auth.require_permissions("tasks.edit")),
) -> Dict[str, Any]:
    """Link a GitHub PR to a task (idempotent on re-link)."""
    repo = _validate_repo(payload.repo)
    number = _validate_number(payload.number)
    url = _pr_url(repo, number)
    with db.get_conn() as conn:
        ensure_schema(conn)
        _require_task(conn, task_id)
        conn.execute(
            "INSERT OR IGNORE INTO task_pr_links (task_id, repo, pr_number, url) "
            "VALUES (?, ?, ?, ?)",
            (task_id, repo, number, url),
        )
        row = conn.execute(
            "SELECT task_id, repo, pr_number, url FROM task_pr_links "
            "WHERE task_id = ? AND repo = ? AND pr_number = ?",
            (task_id, repo, number),
        ).fetchone()
        assert row is not None
        return _row_to_link(row)


@router.delete("/tasks/{task_id}/prs")
def unlink_task_pr(
    task_id: str,
    repo: str = Query(...),
    number: int = Query(...),
    _user: Dict[str, Any] = Depends(auth.require_permissions("tasks.edit")),
) -> Dict[str, bool]:
    """Unlink a GitHub PR from a task (idempotent: missing links are not errors)."""
    clean_repo = _validate_repo(repo)
    clean_number = _validate_number(number)
    with db.get_conn() as conn:
        ensure_schema(conn)
        _require_task(conn, task_id)
        cur = conn.execute(
            "DELETE FROM task_pr_links WHERE task_id = ? AND repo = ? AND pr_number = ?",
            (task_id, clean_repo, clean_number),
        )
        return {"removed": cur.rowcount > 0}


def _verify_signature(body: bytes, header_value: Optional[str], secret: str) -> bool:
    if not header_value or not header_value.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header_value)


@router.post("/webhooks/github")
async def github_webhook(request: Request) -> Dict[str, Any]:
    """GitHub pull_request webhook: merged PRs move linked tasks to in_review.

    No auth header — authenticity comes from the HMAC-SHA256 signature
    (X-Hub-Signature-256) over the raw body. 401 on bad signature, 503 when
    the shared secret is unconfigured. Non-merge events return 200 ignored.
    Never logs the secret or payload contents.
    """
    secret = os.environ.get(WEBHOOK_SECRET_ENV, "")
    if not secret:
        raise HTTPException(status_code=503, detail="GitHub webhook secret is not configured")
    body = await request.body()
    if not _verify_signature(body, request.headers.get(SIGNATURE_HEADER), secret):
        logger.warning("github webhook rejected: bad signature")
        raise HTTPException(status_code=401, detail="Invalid webhook signature")

    event = request.headers.get(EVENT_HEADER, "")
    try:
        payload = json.loads(body.decode("utf-8")) if body else {}
    except (ValueError, UnicodeDecodeError):
        logger.warning("github webhook rejected: malformed JSON body")
        raise HTTPException(status_code=400, detail="Malformed JSON body")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Malformed JSON body")

    if event != "pull_request":
        return {"ignored": True}
    if payload.get("action") != "closed":
        return {"ignored": True}
    pr = payload.get("pull_request")
    if not isinstance(pr, dict) or pr.get("merged") is not True:
        return {"ignored": True}

    number = pr.get("number")
    if not isinstance(number, int) or isinstance(number, bool) or number < 1:
        return {"ignored": True}
    repo = ""
    base = pr.get("base")
    if isinstance(base, dict) and isinstance(base.get("repo"), dict):
        repo = str(base["repo"].get("full_name") or "")
    if not repo and isinstance(payload.get("repository"), dict):
        repo = str(payload["repository"].get("full_name") or "")
    if not repo:
        return {"ignored": True}

    moved: List[tuple] = []
    with db.get_conn() as conn:
        ensure_schema(conn)
        rows = conn.execute(
            "SELECT t.id, t.status FROM task_pr_links l "
            "JOIN tasks t ON t.id = l.task_id "
            "WHERE l.repo = ? AND l.pr_number = ?",
            (repo, number),
        ).fetchall()
        for r in rows:
            if r["status"] == "done":
                continue
            old_status = str(r["status"])
            conn.execute(
                "UPDATE tasks SET status = 'in_review', updated_at = datetime('now') WHERE id = ?",
                (r["id"],),
            )
            moved.append((r["id"], old_status))
    # Trail entries only after the status updates committed (guarded inside
    # log_activity; a logging outage never breaks the webhook).
    for task_id, old_status in moved:
        db.log_activity(
            task_id,
            actor=None,  # System actor for webhook-driven moves
            action=db.ACTIVITY_ACTION_UPDATED,
            field="status",
            old_value=old_status,
            new_value="in_review",
        )
    moved_ids = [task_id for task_id, _ in moved]
    logger.info("github webhook: merge %s #%d moved %d task(s)", repo, number, len(moved_ids))
    return {"ignored": False, "moved": moved_ids}
