"""SQLite database layer for SprintFlow."""
from __future__ import annotations

import logging
import json
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Generator, List, Optional

from fastapi import HTTPException

logger = logging.getLogger("sprintflow.db")

DB_PATH = os.environ.get(
    "SPRINTFLOW_DB_PATH",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "sprintflow.db"),
)

DEFAULT_TEAM = [
    ("m1", "Lead Dev", "Architecture", "bg-indigo-600"),
    ("m2", "Frontend Eng", "UI & State", "bg-sky-600"),
    ("m3", "Backend Eng", "API & Data", "bg-emerald-600"),
    ("m4", "QA Engineer", "Automation", "bg-amber-600"),
    ("m5", "DevOps Eng", "Cloud & CI/CD", "bg-rose-600"),
    ("m6", "UI/UX Design", "Design System", "bg-violet-600"),
]

DEFAULT_TASKS = [
    ("DEV-101", "OAuth2 SSO & RBAC Middleware", "Enforce role-based access guards across all v2 REST endpoints and support token refresh rotation.", "m3", "2026-11-28", "in_progress", "critical", "Sprint 14", 8, "API"),
    ("DEV-102", "Real-Time Notification Drawer UI", "Build slide-over notification center with unread badge sync and mark-all-read action.", "m2", "2026-11-29", "in_progress", "high", "Sprint 14", 5, "Frontend"),
    ("DEV-103", "Blue-Green Zero-Downtime Pipeline", "Configure automated canary health checks and instant rollback workflow in staging and production.", "m5", "2026-11-30", "in_progress", "high", "Sprint 14", 5, "DevOps"),
    ("DEV-104", "API Rate Limiter & Audit Logging", "Add sliding-window rate limits per workspace key and structured JSON audit events.", "m1", "2026-11-27", "in_review", "critical", "Sprint 14", 5, "Backend"),
    ("DEV-105", "Checkout & Billing Regression Suite", "End-to-end Playwright test coverage for upgrade, downgrade, and invoice webhook flows.", "m4", "2026-11-28", "in_review", "medium", "Sprint 14", 3, "QA"),
    ("DEV-106", "Executive CSV & PDF Sprint Export", "Allow managers to download current sprint KPIs and task breakdown for weekly reviews.", "m2", "2026-12-02", "todo", "medium", "Sprint 14", 3, "Frontend"),
    ("DEV-107", "PostgreSQL Read Replica Failover Drill", "Simulate primary DB outage and validate automatic read-replica promotion under 45 seconds.", "m5", "2026-12-03", "todo", "high", "Sprint 14", 5, "DevOps"),
    ("DEV-108", "Mobile Responsive Table & Card Tokens", "Finalize spacing, typography, and tap targets for narrow tablet and mobile viewports.", "m6", "2026-12-04", "todo", "low", "Sprint 14", 2, "Design"),
    ("DEV-109", "SQLite Schema & REST API Persistence", "Apply normalized tables for sprint_tasks and team_members with indexed status lookups.", "m3", "2026-11-24", "done", "critical", "Sprint 14", 5, "Backend"),
    ("DEV-110", "Design System Dark Mode Palette", "Deliver WCAG AA contrast-checked surface, border, and semantic priority tokens.", "m6", "2026-11-25", "done", "medium", "Sprint 14", 3, "Design"),
    ("DEV-111", "Automated Staging Smoke Tests", "Run post-deploy API and login smoke checks on every pull request merge.", "m4", "2026-11-25", "done", "high", "Sprint 14", 3, "QA"),
    ("DEV-112", "Multi-Tenant Webhook Retry Queue", "Implement exponential backoff dead-letter queue for failed outbound customer webhooks.", "m3", "2026-12-11", "backlog", "high", "Sprint 15", 8, "Backend"),
    ("DEV-113", "Load Testing 10k Concurrent Sessions", "Benchmark API gateway latency and DB connection pool saturation at peak traffic.", "m4", "2026-12-10", "backlog", "critical", "Sprint 15", 5, "QA"),
    ("DEV-114", "Custom Dashboard Widget Layout Preferences", "Allow leads to toggle visibility and order of executive KPI cards.", "m2", "2026-12-15", "backlog", "medium", "Sprint 15", 5, "Frontend"),
    ("DEV-115", "Automated Compliance Evidence Collector", "Archive weekly access reviews and deployment logs into encrypted object storage.", "m1", "2026-12-18", "backlog", "low", "Backlog", 3, "DevOps"),
]


DEFAULT_SPRINTS = [
    ("Sprint 14", "Sprint 14", "2026-11-23", 14),
    ("Sprint 15", "Sprint 15", "2026-12-07", 14),
]

# Story-points scale: admin-configurable picker options. The default
# preserves the historical fixed picker ([1,2,3,5,8,13]) so existing
# boards behave identically until an admin changes the scale.
DEFAULT_POINTS_SCALE = [1, 2, 3, 5, 8, 13]
POINTS_SCALE_SETTING_KEY = "points_scale"


@contextmanager
def get_conn(db_path: Optional[str] = None) -> Generator[sqlite3.Connection, None, None]:
    conn = sqlite3.connect(db_path or DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Optional[str] = None) -> None:
    with get_conn(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS team_members (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'Engineer',
                color TEXT NOT NULL DEFAULT 'bg-indigo-600',
                user_id INTEGER NULL UNIQUE REFERENCES users(id) ON DELETE SET NULL,
                capacity_points INTEGER NULL
            );
            """
            + TASKS_TABLE_DDL
            + """
            CREATE TABLE IF NOT EXISTS task_assignees (
                task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                member_id TEXT NULL REFERENCES team_members(id) ON DELETE CASCADE,
                user_id INTEGER NULL REFERENCES users(id) ON DELETE CASCADE,
                CHECK (
                    (member_id IS NOT NULL AND user_id IS NULL)
                    OR (member_id IS NULL AND user_id IS NOT NULL)
                ),
                UNIQUE (task_id, member_id, user_id)
            );

            CREATE UNIQUE INDEX IF NOT EXISTS uq_task_assignee_member
                ON task_assignees(task_id, member_id) WHERE member_id IS NOT NULL;
            CREATE UNIQUE INDEX IF NOT EXISTS uq_task_assignee_user
                ON task_assignees(task_id, user_id) WHERE user_id IS NOT NULL;
            CREATE INDEX IF NOT EXISTS idx_task_assignees_task ON task_assignees(task_id);

            CREATE TABLE IF NOT EXISTS task_tags (
                task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                tag_id TEXT NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                UNIQUE (task_id, tag_id)
            );
            CREATE INDEX IF NOT EXISTS idx_task_tags_task ON task_tags(task_id);
            CREATE INDEX IF NOT EXISTS idx_task_tags_tag ON task_tags(tag_id);

            CREATE TABLE IF NOT EXISTS task_links (
                task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                linked_task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                kind TEXT NOT NULL CHECK(kind IN ('subtask','related')),
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                UNIQUE (task_id, linked_task_id, kind)
            );
            CREATE INDEX IF NOT EXISTS idx_task_links_task ON task_links(task_id);
            CREATE INDEX IF NOT EXISTS idx_task_links_linked ON task_links(linked_task_id);

            CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
            CREATE INDEX IF NOT EXISTS idx_tasks_sprint ON tasks(sprint);
            CREATE INDEX IF NOT EXISTS idx_tasks_priority ON tasks(priority);

            CREATE TABLE IF NOT EXISTS sprints (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                start_date TEXT NOT NULL,
                length_days INTEGER NOT NULL DEFAULT 14,
                status TEXT NOT NULL DEFAULT 'planned'
                    CHECK(status IN ('planned', 'active', 'closed')),
                goal TEXT NULL,
                committed_points_snapshot INTEGER NULL
            );
            -- NOTE: uq_sprints_single_active is created by
            -- _migrate_sprint_status (after the status ALTER), never here:
            -- CREATE INDEX in this script would fail on pre-status tables.

            CREATE TABLE IF NOT EXISTS tags (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                color TEXT NOT NULL DEFAULT 'bg-sky-600'
            );

            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'member'
                    CHECK(role IN ('admin', 'lead', 'member', 'viewer')),
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )

        # Production guard: sample team/tasks seed ONLY when explicitly
        # allowed (dev/tests set SPRINTFLOW_SEED_SAMPLES=1; prod compose does
        # not). Without this, every backend boot resurrects demo data on an
        # intentionally emptied board (member_count == 0 after a wipe).
        if os.environ.get("SPRINTFLOW_SEED_SAMPLES") == "1":
            member_count = conn.execute("SELECT COUNT(*) FROM team_members").fetchone()[0]
            if member_count == 0:
                seed_data(conn)
        # Tag master stays unconditional: the 6 standard tags are functional
        # defaults (task creation defaults to 'Frontend', which must validate),
        # not demo content. Quirk: a deleted standard tag returns on reboot.
        seed_tags(conn)
        # Additive auto-migration for live DBs that predate the sprints table.
        # Unconditional: sprint-targeting flows (promote, pull-to-sprint) need
        # at least one sprint to exist on a fresh production board.
        seed_sprints(conn)
        # Sprint lifecycle migration: sprints.status + single-active index +
        # exactly-one-active data (idempotent, safe for live DBs). Runs after
        # seed_sprints so a fresh board converges on exactly one active.
        _migrate_sprint_status(conn)
        # Sprint goal (P0): nullable goal column, purely additive (existing
        # sprints read goal=None until one is set).
        _migrate_sprint_goal(conn)
        # Commitment snapshot (D-M1): set at activation; purely additive
        # (legacy rows read NULL and fall back to the live membership sum).
        _migrate_sprint_commitment_snapshot(conn)
        # Points scale: seed the default picker options once; an admin edit
        # afterwards is never overwritten (INSERT OR IGNORE).
        seed_points_scale(conn)
        # L10: case-insensitive tag-name uniqueness (dedupe legacy case-only
        # dupes first so the NOCASE index can never break startup).
        _enforce_tag_name_uniqueness(conn)
        # Additive auto-migration: link column for login-user <-> member.
        cols = [r[1] for r in conn.execute("PRAGMA table_info(team_members)").fetchall()]
        if "user_id" not in cols:
            conn.execute("ALTER TABLE team_members ADD COLUMN user_id INTEGER NULL REFERENCES users(id) ON DELETE SET NULL")
        # Member capacity (D-M9): nullable per-member sprint capacity in
        # story points; purely additive (unset reads NULL -> ~13pt fallback).
        _migrate_team_capacity(conn)
        # Manual ranking (additive only): tasks.rank REAL NULL. Runs BEFORE
        # the tag/assignee migrations so a legacy table rebuild (which
        # recreates tasks from TASKS_TABLE_DDL) keeps the new column, and
        # NULL ranks are never backfilled — reads order NULLS LAST + rowid.
        task_cols = [r[1] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()]
        if "rank" not in task_cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN rank REAL NULL")
        # Multi-tag migration (idempotent, PRAGMA-guarded): legacy tasks.tag
        # values are backfilled into task_tags, then the column is dropped.
        # Runs BEFORE the assignee migration: the assignee table-rebuild
        # fallback recreates tasks from TASKS_CORE_COLUMNS (which no longer
        # includes tag), so tag links must already be safe in task_tags.
        _migrate_task_tags(conn)
        # Multi-assignee migration (idempotent, guarded by PRAGMA checks so
        # fresh + already-migrated DBs are no-ops): legacy tasks.assignee_id /
        # tasks.assignee_user_id columns are backfilled into task_assignees,
        # then dropped.
        _migrate_task_assignees(conn)
        # Link-integrity migrations (idempotent, run on every startup):
        # 1) Backfill: dangling user_id (no matching users row) -> NULL so no
        #    ghost linkedUser is ever surfaced.
        conn.execute(
            """
            UPDATE team_members SET user_id = NULL
            WHERE user_id IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM users WHERE users.id = team_members.user_id)
            """
        )
        # 2) Dedupe: keep the lowest-rowid member per user_id, unlink the rest,
        #    so the partial unique index below can be created safely.
        conn.execute(
            """
            UPDATE team_members SET user_id = NULL
            WHERE user_id IS NOT NULL AND rowid NOT IN (
                SELECT MIN(rowid) FROM team_members
                WHERE user_id IS NOT NULL GROUP BY user_id
            )
            """
        )
        # 3) Enforce one-to-one links (fresh + migrated DBs alike). Created here
        #    — after backfill/dedupe — rather than in the CREATE TABLE script
        #    above, so pre-existing dupes can never break startup.
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_team_members_user_id "
            "ON team_members(user_id) WHERE user_id IS NOT NULL"
        )
        # Seed the default admin ONLY on a fresh system (empty users table).
        # A deliberately deleted admin is never resurrected while other
        # users exist (M1); fresh-DB behavior is unchanged.
        seed_users(conn)
        # Per-task activity trail (idempotent; additive for live DBs).
        conn.executescript(TASK_ACTIVITY_DDL)
        # Points-in-trail (D-M3): move entries stamp the task's points at
        # move time; purely additive (legacy entries read NULL and fall
        # back to live points).
        _migrate_task_activity_points(conn)
        # Per-task comment thread (idempotent; additive for live DBs).
        conn.executescript(TASK_COMMENTS_DDL)


def _migrate_task_assignees(conn: sqlite3.Connection) -> None:
    """Backfill task_assignees from legacy tasks columns, then drop them.

    Idempotent: PRAGMA-guarded, so fresh DBs (no legacy columns) and
    already-migrated DBs are no-ops. Only rows referencing existing
    members/users are backfilled (dangling ids are dropped, never ghosted).

    Column removal prefers `ALTER TABLE ... DROP COLUMN`; when that fails
    (SQLite refuses to drop a column named in a table-level FOREIGN KEY
    constraint, which legacy `assignee_id` is), the tasks table is rebuilt
    without the legacy columns instead. Same end state either way.
    """
    task_cols = [r[1] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()]
    if "assignee_id" in task_cols:
        conn.execute(
            """
            INSERT OR IGNORE INTO task_assignees (task_id, member_id, user_id)
            SELECT t.id, t.assignee_id, NULL FROM tasks t
            WHERE t.assignee_id IS NOT NULL
              AND EXISTS (SELECT 1 FROM team_members m WHERE m.id = t.assignee_id)
            """
        )
    if "assignee_user_id" in task_cols:
        conn.execute(
            """
            INSERT OR IGNORE INTO task_assignees (task_id, member_id, user_id)
            SELECT t.id, NULL, t.assignee_user_id FROM tasks t
            WHERE t.assignee_user_id IS NOT NULL
              AND EXISTS (SELECT 1 FROM users u WHERE u.id = t.assignee_user_id)
            """
        )
    for column in ("assignee_id", "assignee_user_id"):
        cols = [r[1] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()]
        if column not in cols:
            continue
        try:
            conn.execute(f"ALTER TABLE tasks DROP COLUMN {column}")
        except sqlite3.OperationalError:
            _rebuild_tasks_without_legacy_columns(conn)


def _migrate_task_tags(conn: sqlite3.Connection) -> None:
    """Backfill task_tags from the legacy tasks.tag column, then drop it.

    Idempotent: PRAGMA-guarded, so fresh DBs (no tag column) and
    already-migrated DBs are no-ops. Unknown legacy values are
    get-or-created first (ensure_tag) so no link is ever lost; NULL/blank
    legacy values fall back to 'Frontend' (the historical column default).
    """
    task_cols = [r[1] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()]
    if "tag" not in task_cols:
        return
    distinct = [r[0] for r in conn.execute("SELECT DISTINCT tag FROM tasks").fetchall()]
    for raw in distinct:
        clean = (raw or "").strip() or "Frontend"
        ensure_tag(conn, clean)
    conn.execute(
        """
        INSERT OR IGNORE INTO task_tags (task_id, tag_id)
        SELECT t.id, g.id FROM tasks t
        JOIN tags g ON g.name = COALESCE(NULLIF(TRIM(t.tag), ''), 'Frontend') COLLATE NOCASE
        """
    )
    try:
        conn.execute("ALTER TABLE tasks DROP COLUMN tag")
    except sqlite3.OperationalError:
        # SQLite < 3.35 or a constrained schema: fall back to the shared
        # table rebuild, which recreates tasks without the tag column
        # (TASKS_CORE_COLUMNS no longer lists it).
        _rebuild_tasks_without_legacy_columns(conn)


TASKS_TABLE_DDL = """
    CREATE TABLE IF NOT EXISTS tasks (
        id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        due_date TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'todo'
            CHECK(status IN ('backlog', 'todo', 'in_progress', 'in_review', 'done')),
        priority TEXT NOT NULL DEFAULT 'medium'
            CHECK(priority IN ('critical', 'high', 'medium', 'low')),
        sprint TEXT NOT NULL DEFAULT 'Sprint 14',
        points INTEGER NOT NULL DEFAULT 3,
        rank REAL NULL,
        created_at TEXT NOT NULL DEFAULT (datetime('now')),
        updated_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
"""

TASKS_CORE_COLUMNS = [
    "id", "title", "description", "due_date", "status", "priority",
    "sprint", "points", "rank", "created_at", "updated_at",
]

TASK_ACTIVITY_DDL = """
    CREATE TABLE IF NOT EXISTS task_activity (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id TEXT NOT NULL,
        actor_id INTEGER NULL,
        actor_name TEXT NOT NULL DEFAULT '',
        actor_email TEXT NOT NULL DEFAULT '',
        action TEXT NOT NULL,
        field TEXT NULL,
        old_value TEXT NULL,
        new_value TEXT NULL,
        points INTEGER NULL,
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE INDEX IF NOT EXISTS idx_task_activity_task
        ON task_activity(task_id, id DESC);
"""
# NOTE: task_activity.task_id deliberately has NO foreign key to tasks.
# A 'deleted' entry is logged after the task row is removed, and the trail
# (including that entry) stays queryable afterwards — GET returns it instead
# of 404ing, so clients stay fail-soft.

# Per-task comment thread. Purely additive: no existing table is altered.
# author_id has no FK (deleted users render as 'Unknown', never ghosted);
# task_id cascades so deleting a task removes its thread.
TASK_COMMENTS_DDL = """
    CREATE TABLE IF NOT EXISTS task_comments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
        author_id INTEGER NOT NULL,
        body TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE INDEX IF NOT EXISTS idx_task_comments_task
        ON task_comments(task_id, id ASC);
"""

# Max comment body length (characters). Enforced as 422 by the pydantic
# model; the router rejects blank-after-strip bodies with 400.
TASK_COMMENT_MAX_BODY = 2000


def _rebuild_tasks_without_legacy_columns(conn: sqlite3.Connection) -> None:
    """Rebuild tasks without legacy assignee/tag columns (DROP fallback).

    Runs with FK enforcement off and legacy_alter_table on (committed out of
    the caller's transaction first, since both PRAGMAs are no-ops inside one)
    so the RENAME neither enforces nor rewrites task_assignees'/task_tags'
    FKs — they keep pointing at `tasks`, which is recreated under the same
    name. The new table keeps every core column and row; indexes are
    recreated.
    """
    cols = [r[1] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()]
    if not ({"assignee_id", "assignee_user_id", "tag"} & set(cols)):
        return
    keep = [c for c in TASKS_CORE_COLUMNS if c in cols]
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("PRAGMA legacy_alter_table = ON")
    try:
        conn.execute("DROP TABLE IF EXISTS _tasks_legacy_assignees")
        conn.execute("DROP INDEX IF EXISTS idx_tasks_status")
        conn.execute("DROP INDEX IF EXISTS idx_tasks_sprint")
        conn.execute("DROP INDEX IF EXISTS idx_tasks_priority")
        conn.execute("ALTER TABLE tasks RENAME TO _tasks_legacy_assignees")
        conn.execute(TASKS_TABLE_DDL)
        collist = ", ".join(keep)
        conn.execute(
            f"INSERT INTO tasks ({collist}) "
            f"SELECT {collist} FROM _tasks_legacy_assignees"
        )
        conn.execute("DROP TABLE _tasks_legacy_assignees")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_sprint ON tasks(sprint)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_priority ON tasks(priority)")
        conn.commit()
    finally:
        conn.execute("PRAGMA legacy_alter_table = OFF")
        conn.execute("PRAGMA foreign_keys = ON")


def seed_data(conn: sqlite3.Connection) -> None:
    conn.executemany(
        "INSERT OR IGNORE INTO team_members (id, name, role, color) VALUES (?, ?, ?, ?)",
        DEFAULT_TEAM,
    )
    conn.executemany(
        """
        INSERT OR IGNORE INTO tasks
            (id, title, description, due_date, status, priority, sprint, points)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [(t[0], t[1], t[2], t[4], t[5], t[6], t[7], t[8]) for t in DEFAULT_TASKS],
    )
    # Seed assignees into the join table (DEFAULT_TASKS[3] is the member id)
    # and tags into task_tags (DEFAULT_TASKS[9] is the tag name).
    seed_sprints(conn)
    seed_tags(conn)
    for task in DEFAULT_TASKS:
        if task[3]:
            conn.execute(
                "INSERT OR IGNORE INTO task_assignees (task_id, member_id, user_id) VALUES (?, ?, NULL)",
                (task[0], task[3]),
            )
        tag_row = conn.execute(
            "SELECT id FROM tags WHERE name = ? COLLATE NOCASE", (task[9],)
        ).fetchone()
        if tag_row:
            conn.execute(
                "INSERT OR IGNORE INTO task_tags (task_id, tag_id) VALUES (?, ?)",
                (task[0], tag_row["id"]),
            )


DEFAULT_TAG_COLOR = "bg-sky-600"

# Display colors for the collected seed tags; unknown tags fall back to DEFAULT_TAG_COLOR.
TAG_SEED_COLORS = {
    "API": "bg-indigo-600",
    "Backend": "bg-emerald-600",
    "Design": "bg-violet-600",
    "DevOps": "bg-amber-600",
    "Frontend": "bg-sky-600",
    "QA": "bg-rose-600",
}


def slugify_tag_id(name: str) -> str:
    """Slugify a tag name into a URL-safe tag id (lowercase, hyphen-joined)."""
    return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")


def seed_tags(conn: sqlite3.Connection) -> None:
    """Idempotently seed the tag master from distinct seed-task tags."""
    seen: List[str] = []
    for task in DEFAULT_TASKS:
        tag = (task[9] or "").strip() or "Frontend"
        if tag not in seen:
            seen.append(tag)
    for tag in seen:
        conn.execute(
            "INSERT OR IGNORE INTO tags (id, name, color) VALUES (?, ?, ?)",
            (slugify_tag_id(tag), tag, TAG_SEED_COLORS.get(tag, DEFAULT_TAG_COLOR)),
        )


def list_tags(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """All tags sorted by name, each with its live task usage count."""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            "SELECT id, name, color FROM tags ORDER BY name COLLATE NOCASE ASC"
        ).fetchall()
        out = []
        for r in rows:
            out.append(
                {
                    "id": r["id"],
                    "name": r["name"],
                    "color": r["color"],
                    "taskCount": tag_usage_count(conn, r["name"]),
                }
            )
        return out


def tag_usage_count(conn: sqlite3.Connection, name: str) -> int:
    """Live task usage for a tag, counted over the task_tags join table.

    Links key on the tag id, so a rename never orphans or double-counts:
    every distinct (task, tag) link counts exactly once for its tag.
    """
    return conn.execute(
        """
        SELECT COUNT(*) FROM task_tags tt
        JOIN tags g ON g.id = tt.tag_id
        WHERE g.name = ? COLLATE NOCASE
        """,
        (name,),
    ).fetchone()[0]


def _enforce_tag_name_uniqueness(conn: sqlite3.Connection) -> None:
    """Enforce case-insensitive tag-name uniqueness (L10).

    Idempotent startup migration: folds legacy case-only dupes ("Foo" vs
    "foo", which the old case-sensitive UNIQUE allowed) into the
    lowest-rowid winner — moving their task_tags links — then enforces a
    NOCASE unique index so concurrent Foo/foo creates can no longer both
    land.
    """
    rows = conn.execute("SELECT rowid, id, name FROM tags ORDER BY rowid ASC").fetchall()
    winners: Dict[str, sqlite3.Row] = {}
    for r in rows:
        key = (r["name"] or "").lower()
        if key not in winners:
            winners[key] = r
            continue
        winner = winners[key]
        # Move the loser's links to the winner (OR IGNORE: a task linked to
        # both keeps one link), then drop any colliding leftovers.
        conn.execute(
            "UPDATE OR IGNORE task_tags SET tag_id = ? WHERE tag_id = ?",
            (winner["id"], r["id"]),
        )
        conn.execute("DELETE FROM task_tags WHERE tag_id = ?", (r["id"],))
        conn.execute("DELETE FROM tags WHERE rowid = ?", (r["rowid"],))
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_tags_name_nocase "
        "ON tags(name COLLATE NOCASE)"
    )


def validate_tags(
    conn: sqlite3.Connection, tags: Optional[List[Any]]
) -> List[str]:
    """Validate task tags against the master; 400 when any is unknown.

    None (omitted) means the ["Frontend"] default; [] is a deliberately
    untagged task. Returns canonical tag NAMEs, deduped (order-preserving);
    accepts slug ids as input for backwards compatibility.
    """
    if tags is None:
        tags = ["Frontend"]
    if not isinstance(tags, list):
        raise HTTPException(status_code=400, detail=f"Invalid tags: {tags!r} (expected a list)")
    # HG-17: cap BEFORE the per-entry SELECT loop (the loop itself is the DoS).
    if len(tags) > MAX_TASK_TAGS:
        raise HTTPException(
            status_code=400,
            detail=f"Too many tags: max {MAX_TASK_TAGS} per task (got {len(tags)})",
        )
    canonical: List[str] = []
    seen = set()
    for tag in tags:
        if not isinstance(tag, str):
            raise HTTPException(status_code=400, detail=f"Unknown tag: {tag!r}")
        # L11: name matches win over id matches, so a cross name/id
        # collision ("L11 Shared" as A's name and B's id) resolves to A.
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


def ensure_tag(conn: sqlite3.Connection, name: Optional[str], color: Optional[str] = None) -> tuple:
    """Get-or-create a tag by name. Returns (id, created)."""
    clean = (name or "").strip() or "Frontend"
    # L9: bounded get-or-create retries. A concurrent creator can slip
    # between the SELECT and the INSERT; on IntegrityError we reselect
    # by name (a hit means we lost cleanly — return the winner) or, for
    # an id-only collision (distinct names, same slug), rescan for a
    # fresh suffixed candidate and retry once.
    for _ in range(2):
        row = conn.execute(
            "SELECT id FROM tags WHERE name = ? COLLATE NOCASE", (clean,)
        ).fetchone()
        if row:
            return row["id"], False
        base = slugify_tag_id(clean) or "tag"
        candidate = base
        suffix = 2
        while conn.execute("SELECT 1 FROM tags WHERE id = ?", (candidate,)).fetchone():
            candidate = f"{base}-{suffix}"
            suffix += 1
        try:
            conn.execute(
                "INSERT INTO tags (id, name, color) VALUES (?, ?, ?)",
                (candidate, clean, (color or "").strip() or DEFAULT_TAG_COLOR),
            )
        except sqlite3.IntegrityError:
            continue
        return candidate, True
    winner = conn.execute(
        "SELECT id FROM tags WHERE name = ? COLLATE NOCASE", (clean,)
    ).fetchone()
    if winner:
        return winner["id"], False
    raise sqlite3.IntegrityError(f"ensure_tag could not create tag: {clean!r}")


def seed_sprints(conn: sqlite3.Connection) -> None:
    conn.executemany(
        "INSERT OR IGNORE INTO sprints (id, name, start_date, length_days) VALUES (?, ?, ?, ?)",
        DEFAULT_SPRINTS,
    )


def seed_points_scale(conn: sqlite3.Connection) -> None:
    """Seed the default points scale once (never overwrites an admin edit)."""
    conn.execute(
        "INSERT OR IGNORE INTO app_settings (key, value) VALUES (?, ?)",
        (POINTS_SCALE_SETTING_KEY, json.dumps(DEFAULT_POINTS_SCALE)),
    )


def get_points_scale(conn: sqlite3.Connection) -> List[int]:
    """Current points scale (ascending ints); default when unset/corrupt.

    Corrupt rows (bad JSON, empty, non-int entries) fall back to the
    default instead of ever raising — reads never 500.
    """
    row = conn.execute(
        "SELECT value FROM app_settings WHERE key = ?", (POINTS_SCALE_SETTING_KEY,)
    ).fetchone()
    if row is None:
        return list(DEFAULT_POINTS_SCALE)
    try:
        raw = json.loads(row["value"])
    except (ValueError, TypeError):
        return list(DEFAULT_POINTS_SCALE)
    if not isinstance(raw, list) or not raw:
        return list(DEFAULT_POINTS_SCALE)
    scale: List[int] = []
    for v in raw:
        if isinstance(v, bool) or not isinstance(v, int):
            return list(DEFAULT_POINTS_SCALE)
        scale.append(v)
    return scale


def set_points_scale(conn: sqlite3.Connection, scale: List[int]) -> List[int]:
    """Persist a validated scale (deduped + ascending); returns stored value."""
    stored = sorted(set(scale))
    conn.execute(
        "INSERT INTO app_settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (POINTS_SCALE_SETTING_KEY, json.dumps(stored)),
    )
    return stored


# Seeded admin login (dev): admin@sprintflow.local / Admin123!
SEED_ADMIN_EMAIL = "admin@sprintflow.local"
SEED_ADMIN_NAME = "Admin"
SEED_ADMIN_PASSWORD = "Admin123!"


def seed_users(conn: sqlite3.Connection) -> None:
    """Seed the default admin login, but ONLY on a fresh system.

    The seed admin is created only when the users table is EMPTY. Once any
    user exists, seeding is skipped — so deleting the seed admin (e.g. after
    rotating to a real admin account) is permanent and a restart can never
    resurrect the public-password login. Board reset/import never touch the
    users table, so logins survive data resets.
    """
    user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if user_count > 0:
        return
    import bcrypt

    password_hash = bcrypt.hashpw(
        SEED_ADMIN_PASSWORD.encode("utf-8"), bcrypt.gensalt()
    ).decode("utf-8")
    cur = conn.execute(
        "INSERT OR IGNORE INTO users (email, name, password_hash, role) VALUES (?, ?, ?, 'admin')",
        (SEED_ADMIN_EMAIL, SEED_ADMIN_NAME, password_hash),
    )
    if cur.rowcount:
        logger.warning(
            "SECURITY: seeded default admin login %s with the public dev "
            "password — rotate it immediately via the Users admin UI",
            SEED_ADMIN_EMAIL,
        )


# Demo login for local GitHub evaluation (demo@sprintflow.local / Demo123!).
SEED_DEMO_EMAIL = "demo@sprintflow.local"
SEED_DEMO_NAME = "Demo"
SEED_DEMO_PASSWORD = "Demo123!"


def seed_demo_user(conn: sqlite3.Connection) -> None:
    """INSERT OR IGNORE the demo login. Never overwrites an existing row."""
    # HG-06: SELECT-before-hash — the row usually exists (INSERT OR IGNORE
    # would be a no-op for it), so skip the bcrypt cost-12 burn on every hit
    # of the public, unthrottled POST /api/demo/reset.
    existing = conn.execute(
        "SELECT id FROM users WHERE email = ?", (SEED_DEMO_EMAIL,)
    ).fetchone()
    if existing is not None:
        return
    import bcrypt

    password_hash = bcrypt.hashpw(
        SEED_DEMO_PASSWORD.encode("utf-8"), bcrypt.gensalt()
    ).decode("utf-8")
    conn.execute(
        "INSERT OR IGNORE INTO users (email, name, password_hash, role) VALUES (?, ?, ?, 'admin')",
        (SEED_DEMO_EMAIL, SEED_DEMO_NAME, password_hash),
    )


def reset_db(db_path: Optional[str] = None) -> None:
    with get_conn(db_path) as conn:
        conn.execute("DELETE FROM task_activity")
        conn.execute("DELETE FROM task_comments")
        conn.execute("DELETE FROM task_tags")
        conn.execute("DELETE FROM task_assignees")
        conn.execute("DELETE FROM task_links")
        conn.execute("DELETE FROM tasks")
        conn.execute("DELETE FROM team_members")
        conn.execute("DELETE FROM sprints")
        conn.execute("DELETE FROM tags")
        seed_data(conn)
        _migrate_sprint_status(conn)
        # Reset restores the default scale (admin edits are board config).
        conn.execute("DELETE FROM app_settings WHERE key = ?", (POINTS_SCALE_SETTING_KEY,))
        seed_points_scale(conn)


MAX_ASSIGNEES = 10

# HG-19: bounded reads. The board historically fetched every task, every
# trail entry, and every sprint-move row in one unbounded query; large
# boards amplified each refresh into multi-MB responses. GET /api/tasks now
# pages (?limit=&offset=, default 200 / max 1000, same array envelope).
TASKS_DEFAULT_LIMIT = 200
TASKS_MAX_LIMIT = 1000
# Single-task activity trail: newest-first, newest 500 kept.
TASK_ACTIVITY_LIMIT = 500
# Sprint-report move scan: newest 2000 sprint-field entries per sprint.
SPRINT_REPORT_TRAIL_LIMIT = 2000


def clamp_tasks_page(limit: Any, offset: Any) -> tuple[int, int]:
    """Clamp ?limit=&offset= for GET /api/tasks (HG-19).

    Default limit 200, max 1000, min 1; offset floors at 0. Never raises —
    missing/garbage/negative values degrade to safe defaults instead of
    422s, so old clients (no params) and sloppy ones keep working.
    """
    try:
        lim = int(limit) if limit is not None else TASKS_DEFAULT_LIMIT
    except (TypeError, ValueError):
        lim = TASKS_DEFAULT_LIMIT
    if lim < 1:
        lim = 1
    elif lim > TASKS_MAX_LIMIT:
        lim = TASKS_MAX_LIMIT
    try:
        off = int(offset) if offset is not None else 0
    except (TypeError, ValueError):
        off = 0
    if off < 0:
        off = 0
    return lim, off

# HG-17: max tags per task. Uncapped lists meant thousands of validating
# SELECTs per request (validate_tags does one SELECT per entry).
MAX_TASK_TAGS = 20

# L14: max task ids per assignee-lookup query (well under SQLite's 32766
# default bind-variable limit).
_ASSIGNEE_LOOKUP_CHUNK = 500

TASK_ASSIGNEES_SQL = """
    SELECT ta.task_id, ta.member_id, ta.user_id,
           m.name AS member_name, m.role AS member_role, m.color AS member_color,
           u.name AS user_name, u.email AS user_email, u.role AS user_role
    FROM task_assignees ta
    LEFT JOIN team_members m ON m.id = ta.member_id
    LEFT JOIN users u ON u.id = ta.user_id
"""


def _assignee_entry(row: sqlite3.Row) -> Optional[Dict[str, Any]]:
    """One enriched assignee dict, or None for a dangling (ghost) row."""
    if row["member_id"] is not None:
        if row["member_name"] is None:  # dangling member: ghost-free skip
            return None
        return {
            "type": "member",
            "id": row["member_id"],
            "name": row["member_name"],
            "role": row["member_role"],
            "color": row["member_color"],
        }
    if row["user_name"] is None:  # dangling user: ghost-free skip
        return None
    return {
        "type": "user",
        "id": row["user_id"],
        "name": row["user_name"],
        "email": row["user_email"],
        "role": row["user_role"],
    }


def assignees_by_task(
    conn: sqlite3.Connection, task_ids: List[str]
) -> Dict[str, List[Dict[str, Any]]]:
    """Batch-fetch enriched assignees for many tasks (JOIN queries, chunked)."""
    out: Dict[str, List[Dict[str, Any]]] = {tid: [] for tid in task_ids}
    if not task_ids:
        return out
    # Dedupe (order-preserving): a single IN query never multiplies rows for
    # repeated ids, and chunking must preserve that.
    unique: List[str] = list(dict.fromkeys(task_ids))
    # L14: chunk so a huge id list can never breach SQLite's variable limit
    # (default 32766 bind params) with a 500; 500/batch keeps margin.
    for start in range(0, len(unique), _ASSIGNEE_LOOKUP_CHUNK):
        batch = unique[start:start + _ASSIGNEE_LOOKUP_CHUNK]
        placeholders = ",".join("?" for _ in batch)
        rows = conn.execute(
            TASK_ASSIGNEES_SQL + f" WHERE ta.task_id IN ({placeholders}) ORDER BY ta.rowid ASC",
            batch,
        ).fetchall()
        for r in rows:
            entry = _assignee_entry(r)
            if entry is not None:
                out.setdefault(r["task_id"], []).append(entry)
    return out


def assignees_for_task(
    conn: sqlite3.Connection, task_id: str
) -> List[Dict[str, Any]]:
    """Enriched assignees for a single task (JOIN-enriched, [] when none)."""
    return assignees_by_task(conn, [task_id]).get(task_id, [])


def row_to_task(
    row: sqlite3.Row,
    assignees: Optional[List[Dict[str, Any]]] = None,
    tags: Optional[List[str]] = None,
    links: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    task = {
        "id": row["id"],
        "title": row["title"],
        "description": row["description"],
        "assignees": list(assignees) if assignees else [],
        "dueDate": row["due_date"],
        "status": row["status"],
        "priority": row["priority"],
        "sprint": row["sprint"],
        "points": row["points"],
        "tags": list(tags) if tags else [],
        # Manual rank (None for never-ranked rows; "rank" key guarded for
        # pre-migration SELECT shapes — init_db always adds the column).
        "rank": row["rank"] if "rank" in row.keys() else None,
    }
    task["parent"] = links["parent"] if links else None
    task["subtasks"] = list(links["subtasks"]) if links else []
    task["related"] = list(links["related"]) if links else []
    return task


def link_payloads_for_tasks(
    conn: sqlite3.Connection, task_ids: List[str]
) -> Dict[str, Dict[str, Any]]:
    """Batch embedded link payloads for many tasks (HG-18: kills the N+1).

    One task_links query per chunk (each id binds twice — either endpoint
    may hold the link) plus one summaries lookup, versus 4 queries per
    task before. Shapes match the old per-task logic exactly: subtasks in
    rowid order, related sorted by id (UNION ORDER BY id), first-rowid
    parent (single-parent guard makes multi-parent legacy rows moot).
    """
    out: Dict[str, Dict[str, Any]] = {
        tid: {"parent": None, "subtasks": [], "related": []} for tid in task_ids
    }
    if not task_ids:
        return out
    wanted = set(task_ids)
    unique: List[str] = list(dict.fromkeys(task_ids))
    parent_of: Dict[str, str] = {}
    subtasks_of: Dict[str, List[str]] = {}
    related_of: Dict[str, set] = {}
    seen = set()
    # 2 bind params per id (either endpoint) — half the L14 chunk stays
    # well under SQLite's 32766 bind-variable limit.
    chunk = _ASSIGNEE_LOOKUP_CHUNK // 2
    for start in range(0, len(unique), chunk):
        batch = unique[start:start + chunk]
        placeholders = ",".join("?" for _ in batch)
        rows = conn.execute(
            "SELECT task_id, linked_task_id, kind FROM task_links "
            f"WHERE task_id IN ({placeholders}) "
            f"OR linked_task_id IN ({placeholders}) "
            "ORDER BY rowid",
            (*batch, *batch),
        ).fetchall()
        for r in rows:
            key = (r["task_id"], r["linked_task_id"], r["kind"])
            if key in seen:
                continue  # endpoints split across chunks: row returned twice
            seen.add(key)
            src, dst, kind = key
            if kind == TASK_LINK_SUBTASK:
                if src in wanted:
                    subtasks_of.setdefault(src, []).append(dst)
                if dst in wanted and dst not in parent_of:
                    parent_of[dst] = src
            elif kind == TASK_LINK_RELATED:
                if src in wanted:
                    related_of.setdefault(src, set()).add(dst)
                if dst in wanted:
                    related_of.setdefault(dst, set()).add(src)
    linked_ids = (
        list(parent_of.values())
        + [i for ids in subtasks_of.values() for i in ids]
        + [i for ids in related_of.values() for i in ids]
    )
    summaries = link_summaries(conn, linked_ids)
    for tid in unique:
        pid = parent_of.get(tid)
        out[tid] = {
            "parent": summaries.get(pid) if pid else None,
            "subtasks": [
                summaries[i] for i in subtasks_of.get(tid, []) if i in summaries
            ],
            "related": [
                summaries[i]
                for i in sorted(related_of.get(tid, ()))
                if i in summaries
            ],
        }
    return out


def link_payload_for_task(conn: sqlite3.Connection, task_id: str) -> Dict[str, Any]:
    """Embedded link summaries for one task: parent/subtasks/related.

    Thin wrapper over link_payloads_for_tasks (HG-18): one code path so
    the shape cannot drift; single-task callers issue 2 queries.
    """
    return link_payloads_for_tasks(conn, [task_id])[task_id]


def fetch_task(conn: sqlite3.Connection, task_id: str) -> Dict[str, Any]:
    """Single task row with its JOIN-enriched assignees and tags attached."""
    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return row_to_task(
        row,
        assignees_for_task(conn, task_id),
        tags_for_task(conn, task_id),
        link_payload_for_task(conn, task_id),
    )


def next_task_id(conn: sqlite3.Connection) -> str:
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


def next_rank_in_bucket(conn: sqlite3.Connection, sprint: str, status: str) -> float:
    """Next manual rank for a new task: per-bucket MAX(rank)+1, NULL-safe.

    Rank is scoped to the sprint-plus-status bucket; an empty or fully
    unranked bucket starts at 1.0.
    """
    row = conn.execute(
        'SELECT MAX("rank") AS m FROM tasks WHERE sprint = ? AND status = ?',
        (sprint, status),
    ).fetchone()
    top = row["m"] if row is not None else None
    return float(top) + 1.0 if top is not None else 1.0


def require_target_sprint_open(conn: sqlite3.Connection, sprint_id: Any) -> None:
    """D-M2: block task writes that target a closed sprint (400).

    Only the TARGET is checked, so moving a task OUT of a closed sprint
    stays allowed (the escape hatch). The 'Backlog' pseudo-sprint and
    unknown sprint refs are never blocked (legacy free-form values keep
    working); the lookup matches id first, then name case-insensitively.
    Stored status only — deliberately NO convergence here: HG-09 forbids
    task writes from persisting date-true closes of unrelated sprints as
    a side effect (a window-ended sprint still stored open accepts the
    write; the next converging read closes it around the task, which is
    exactly the auto-close-moves-no-tasks contract).
    """
    target = str(sprint_id).strip() if sprint_id is not None else ""
    if not target or target.lower() == "backlog":
        return
    row = conn.execute("SELECT status FROM sprints WHERE id = ?", (target,)).fetchone()
    if row is None:
        row = conn.execute(
            "SELECT status FROM sprints WHERE name = ? COLLATE NOCASE", (target,)
        ).fetchone()
    if row is not None and (row["status"] or "planned") == "closed":
        raise HTTPException(
            status_code=400, detail=f"Cannot move task to closed sprint: {target}"
        )


def move_task_rank(
    conn: sqlite3.Connection,
    task_id: str,
    before_id: Optional[str] = None,
    after_id: Optional[str] = None,
    status: Optional[str] = None,
    sprint: Optional[str] = None,
) -> Dict[str, Any]:
    """Move a task to a manual-rank position (fractional ranking).

    before_id/after_id are neighbor ids in the target bucket; both null
    moves to the end of the bucket. The target bucket is the explicit
    status/sprint when given, else the neighbors' shared bucket (adopted —
    a cross-bucket move re-ranks the task into the target bucket), else
    the mover's own bucket. Unknown task/neighbor ids are 404;
    contradictory neighbors (self-refs, duplicates, reversed order, or
    neighbors outside the explicit target bucket) are 422.

    D-M2: a move whose target sprint differs from the mover's and resolves
    to a closed sprint is a 400 (moves out of closed stay allowed).

    Only the mover's row is ever written: the new rank is the fractional
    midpoint between the nearest ranked rows around the insertion point
    (NULL ranks are skipped when scanning for bounds, mirroring the
    NULLS LAST read order). Returns the refreshed task dict.
    """
    mover = conn.execute(
        "SELECT id, sprint, status FROM tasks WHERE id = ?", (task_id,)
    ).fetchone()
    if mover is None:
        raise HTTPException(status_code=404, detail="Task not found")
    if before_id == task_id or after_id == task_id:
        raise HTTPException(
            status_code=422, detail="Cannot rank a task relative to itself"
        )
    if before_id is not None and before_id == after_id:
        raise HTTPException(
            status_code=422, detail="before_id and after_id must differ"
        )

    def _neighbor(nid: str) -> sqlite3.Row:
        row = conn.execute(
            'SELECT id, sprint, status, "rank" FROM tasks WHERE id = ?', (nid,)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail=f"Task not found: {nid}")
        return row

    before = _neighbor(before_id) if before_id is not None else None
    after = _neighbor(after_id) if after_id is not None else None

    mover_sprint, mover_status = str(mover["sprint"]), str(mover["status"])
    target_sprint = sprint.strip() if sprint is not None else mover_sprint
    target_status = status if status is not None else mover_status
    if sprint is not None and not target_sprint:
        raise HTTPException(status_code=400, detail="Task sprint must not be blank")
    explicit_target = status is not None or sprint is not None
    if explicit_target:
        for neighbor in (before, after):
            if neighbor is not None and (
                neighbor["sprint"] != target_sprint
                or neighbor["status"] != target_status
            ):
                raise HTTPException(
                    status_code=422,
                    detail=f"Neighbor {neighbor['id']} is not in the target bucket",
                )
    else:
        buckets = {
            (str(n["sprint"]), str(n["status"]))
            for n in (before, after)
            if n is not None
        }
        if len(buckets) > 1:
            raise HTTPException(
                status_code=422,
                detail="before_id and after_id are in different buckets",
            )
        if buckets:
            target_sprint, target_status = buckets.pop()

    rows = conn.execute(
        'SELECT id, "rank" FROM tasks WHERE sprint = ? AND status = ? AND id != ? '
        'ORDER BY "rank" NULLS LAST, rowid ASC',
        (target_sprint, target_status, task_id),
    ).fetchall()
    ids = [r["id"] for r in rows]
    if after_id is None and before_id is None:
        index = len(ids)
    elif after_id is not None and before_id is not None:
        pos_after, pos_before = ids.index(after_id), ids.index(before_id)
        if pos_after >= pos_before:
            raise HTTPException(
                status_code=422, detail="after_id must precede before_id"
            )
        index = pos_before
    elif after_id is not None:
        index = ids.index(after_id) + 1
    else:
        assert before_id is not None
        index = ids.index(before_id)

    prev_rank: Optional[float] = None
    for row in reversed(rows[:index]):
        if row["rank"] is not None:
            prev_rank = float(row["rank"])
            break
    next_rank: Optional[float] = None
    for row in rows[index:]:
        if row["rank"] is not None:
            next_rank = float(row["rank"])
            break
    if prev_rank is None and next_rank is None:
        new_rank = 1.0
    elif prev_rank is None:
        assert next_rank is not None
        new_rank = next_rank - 1.0
    elif next_rank is None:
        new_rank = prev_rank + 1.0
    else:
        # Degenerate equal bounds (duplicate ranks) collapse the midpoint
        # onto the bound itself; ordering then falls back to rowid among
        # the equals — bounded, never an error.
        new_rank = (prev_rank + next_rank) / 2.0

    # D-M2: a cross-bucket rank move into a closed sprint is a 400; moves
    # within the sprint (or out of a closed one) are unaffected.
    if target_sprint != mover_sprint:
        require_target_sprint_open(conn, target_sprint)

    conn.execute(
        'UPDATE tasks SET "rank" = ?, sprint = ?, status = ?, '
        "updated_at = datetime('now') WHERE id = ?",
        (new_rank, target_sprint, target_status, task_id),
    )
    return fetch_task(conn, task_id)


def sprint_end_date(start_date: str, length_days: int) -> str:
    """End date of a sprint: the Nth WORKING day (Mon-Fri).

    length_days counts working days only. The start date is day 1 when it
    falls on Mon-Fri; a weekend start rolls forward to the following Monday,
    which is then counted as day 1. Existing stored length_days values are
    reinterpreted as working days (no data migration).
    """
    current = date.fromisoformat(start_date)
    if current.weekday() == 5:  # Saturday -> Monday
        current += timedelta(days=2)
    elif current.weekday() == 6:  # Sunday -> Monday
        current += timedelta(days=1)
    remaining = length_days - 1
    while remaining > 0:
        current += timedelta(days=1)
        if current.weekday() < 5:
            remaining -= 1
    return current.isoformat()


def row_to_sprint(row: sqlite3.Row) -> Dict[str, Any]:
    length_days = int(row["length_days"])
    try:
        sprint_status = row["status"] or "planned"
    except (IndexError, KeyError):
        sprint_status = "planned"
    try:
        goal = row["goal"]
    except (IndexError, KeyError):
        goal = None
    return {
        "id": row["id"],
        "name": row["name"],
        "startDate": row["start_date"],
        "lengthDays": length_days,
        "endDate": sprint_end_date(row["start_date"], length_days),
        "status": sprint_status,
        "goal": goal,
    }


def list_sprints(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_conn(db_path) as conn:
        _converge_sprint_statuses(conn)  # date-driven statuses, committed with the read
        rows = conn.execute("SELECT * FROM sprints ORDER BY start_date ASC").fetchall()
        return [row_to_sprint(r) for r in rows]


def list_sprint_id_names(db_path: Optional[str] = None) -> List[Dict[str, str]]:
    """Raw id/name pairs WITHOUT converging (HG-09).

    Collision checks (PUT rename) must not persist date-true closes of
    unrelated sprints as a side effect — not even when the rename then 409s.
    """
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT id, name FROM sprints").fetchall()
        return [{"id": r["id"], "name": r["name"]} for r in rows]


def update_sprint(
    sprint_id: str,
    start_date: Optional[str] = None,
    length_days: Optional[int] = None,
    name: Optional[str] = None,
    goal: Optional[str] = None,
    goal_provided: bool = False,
    db_path: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    with get_conn(db_path) as conn:
        existing = conn.execute("SELECT id FROM sprints WHERE id = ?", (sprint_id,)).fetchone()
        if not existing:
            return None
        if name is not None and name.strip() != "":
            conn.execute("UPDATE sprints SET name = ? WHERE id = ?", (name.strip(), sprint_id))
        if start_date is not None:
            conn.execute("UPDATE sprints SET start_date = ? WHERE id = ?", (start_date, sprint_id))
        if length_days is not None:
            conn.execute("UPDATE sprints SET length_days = ? WHERE id = ?", (length_days, sprint_id))
        if name is not None:
            conn.execute("UPDATE sprints SET name = ? WHERE id = ?", (name, sprint_id))
        if goal_provided:
            # Omitted (goal_provided=False) keeps the stored goal; explicit
            # null or blank/whitespace clears it to NULL; text is stored
            # stripped. Max length is enforced by the pydantic model (422).
            clean = goal.strip() if isinstance(goal, str) else ""
            conn.execute(
                "UPDATE sprints SET goal = ? WHERE id = ?",
                (clean if clean else None, sprint_id),
            )
        row = conn.execute("SELECT * FROM sprints WHERE id = ?", (sprint_id,)).fetchone()
        # L13: the row can vanish mid-update (reset race) — None-safe so the
        # router maps it to 404 instead of TypeErroring into a 500.
        if row is None:
            return None
        return row_to_sprint(row)


SPRINT_STATUSES = ("planned", "active", "closed")

SINGLE_ACTIVE_INDEX_DDL = (
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_sprints_single_active "
    "ON sprints(status) WHERE status = 'active'"
)


def _pick_active_id(rows: List[sqlite3.Row]) -> str:
    """First sprint (in start_date order) whose range contains today, else first."""
    today = _utc_today_iso()
    for r in rows:
        try:
            end = sprint_end_date(r["start_date"], int(r["length_days"]))
        except (ValueError, TypeError):
            continue
        if r["start_date"] <= today <= end:
            return r["id"]
    return rows[0]["id"]


def _ensure_single_active(conn: sqlite3.Connection) -> None:
    """Data migration: converge on exactly one active sprint.

    - Several actives (legacy) -> keep the container-of-today (else first),
      demote the rest to 'planned'.
    - No active -> promote the container-of-today (else first by start_date).
    - Closed sprints are never resurrected; all-closed stays at zero actives.
    """
    rows = conn.execute(
        "SELECT id, start_date, length_days, status FROM sprints ORDER BY start_date ASC"
    ).fetchall()
    if not rows:
        return
    actives = [r for r in rows if r["status"] == "active"]
    if len(actives) > 1:
        keep = _pick_active_id(actives)
        conn.execute(
            "UPDATE sprints SET status = 'planned' WHERE status = 'active' AND id != ?",
            (keep,),
        )
        return
    if len(actives) == 1:
        return
    candidates = [r for r in rows if r["status"] != "closed"]
    if not candidates:
        return
    conn.execute(
        "UPDATE sprints SET status = 'active' WHERE id = ?",
        (_pick_active_id(candidates),),
    )


def _converge_sprint_statuses(conn: sqlite3.Connection) -> None:
    """Date-driven status convergence (idempotent).

    Runs on every sprint-list read and at boot: sprints whose working-day
    window ended before today become 'closed' whatever the stored flag was,
    then the usual single-active rule activates the container-of-today when
    no sprint is left active. Status labels only — tasks are never moved
    (no rollover), and 'closed' is never resurrected. 'Today' is the UTC
    calendar day (D-M11), matching the UTC trail stamps.
    """
    rows = conn.execute(
        "SELECT id, start_date, length_days, status FROM sprints ORDER BY start_date ASC"
    ).fetchall()
    if not rows:
        return
    today = _utc_today_iso()
    for r in rows:
        if r["status"] == "closed":
            continue
        try:
            end = sprint_end_date(r["start_date"], int(r["length_days"]))
        except (ValueError, TypeError):
            continue
        if end < today:
            conn.execute("UPDATE sprints SET status = 'closed' WHERE id = ?", (r["id"],))
    _ensure_single_active(conn)


def _migrate_sprint_status(conn: sqlite3.Connection) -> None:
    """Schema + data migration for the sprint lifecycle (idempotent).

    Pre-status DBs get `sprints.status` via a PRAGMA-guarded ALTER; every DB
    gets the single-active partial unique index and exactly-one-active data.
    """
    cols = [r[1] for r in conn.execute("PRAGMA table_info(sprints)").fetchall()]
    if "status" not in cols:
        conn.execute(
            "ALTER TABLE sprints ADD COLUMN status TEXT NOT NULL DEFAULT 'planned' "
            "CHECK(status IN ('planned', 'active', 'closed'))"
        )
    _converge_sprint_statuses(conn)
    conn.execute(SINGLE_ACTIVE_INDEX_DDL)


def _migrate_sprint_goal(conn: sqlite3.Connection) -> None:
    """Additive migration: sprints.goal (nullable sprint goal, max 280 chars).

    Idempotent + PRAGMA-guarded: legacy DBs gain the column via ALTER;
    fresh DBs already carry it in the CREATE TABLE script. No backfill —
    pre-existing sprints read goal=None (unset) until one is saved.
    """
    cols = [r[1] for r in conn.execute("PRAGMA table_info(sprints)").fetchall()]
    if "goal" not in cols:
        conn.execute("ALTER TABLE sprints ADD COLUMN goal TEXT NULL")


def _migrate_sprint_commitment_snapshot(conn: sqlite3.Connection) -> None:
    """Additive migration: sprints.committed_points_snapshot (D-M1).

    Idempotent + PRAGMA-guarded: legacy DBs gain the INTEGER NULL column
    via ALTER; fresh DBs already carry it in the CREATE TABLE script. No
    backfill — pre-existing sprints read NULL and fall back to the live
    membership sum until their next activation snapshots them.
    """
    cols = [r[1] for r in conn.execute("PRAGMA table_info(sprints)").fetchall()]
    if "committed_points_snapshot" not in cols:
        conn.execute("ALTER TABLE sprints ADD COLUMN committed_points_snapshot INTEGER NULL")


def _migrate_team_capacity(conn: sqlite3.Connection) -> None:
    """Additive migration: team_members.capacity_points (D-M9).

    Idempotent + PRAGMA-guarded: legacy DBs gain the INTEGER NULL column
    via ALTER; fresh DBs already carry it in the CREATE TABLE script. No
    backfill — pre-existing members read NULL (unset) and the dashboard
    keeps its ~13pt heuristic fallback until a capacity is saved.
    """
    cols = [r[1] for r in conn.execute("PRAGMA table_info(team_members)").fetchall()]
    if "capacity_points" not in cols:
        conn.execute("ALTER TABLE team_members ADD COLUMN capacity_points INTEGER NULL")


def _migrate_task_activity_points(conn: sqlite3.Connection) -> None:
    """Additive migration: task_activity.points (D-M3).

    Idempotent + PRAGMA-guarded: legacy DBs gain the INTEGER NULL column
    via ALTER; fresh DBs already carry it in TASK_ACTIVITY_DDL. No
    backfill — pre-existing entries read NULL and fall back to live
    points. No-op when the table itself does not exist yet (callers run
    the DDL first, but direct library use may not have).
    """
    table = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'task_activity'"
    ).fetchone()
    if table is None:
        return
    cols = [r[1] for r in conn.execute("PRAGMA table_info(task_activity)").fetchall()]
    if "points" not in cols:
        conn.execute("ALTER TABLE task_activity ADD COLUMN points INTEGER NULL")


def _utc_today_iso() -> str:
    """Server 'today' as an ISO calendar date, always in UTC (D-M11).

    Trail stamps (datetime('now')) and tasks.created_at are UTC, while the
    container clock may be local (prod runs IST). Deriving convergence
    cutoffs from local date.today() attributes creates/moves between
    00:00-05:30 IST to the wrong calendar day, so every server-side
    'today' — sprint convergence here, and the UTC day-prefix
    comparisons in get_cumulative_flow alongside — uses the UTC calendar
    day instead.
    """
    return datetime.now(timezone.utc).date().isoformat()


def slugify_sprint_id(name: str) -> str:
    """Slugify a sprint name into a URL-safe sprint id (same rules as tags)."""
    return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-") or "sprint"


def create_sprint(
    name: str,
    start_date: str,
    length_days: int = 14,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a planned sprint; id is the slug of the name (409 on duplicate)."""
    clean = name.strip()
    sprint_id = slugify_sprint_id(name)
    with get_conn(db_path) as conn:
        # Mirror the PUT rename guard: no UNIQUE constraint on sprints.name,
        # so reject names (or derived ids) colliding with another sprint's id
        # or name case-insensitively — otherwise id-or-name lookups (board
        # filter, burndown) go ambiguous. Slug ids ('sprint-16') never equal
        # legacy ids ('Sprint 14'), so the PK alone can't catch 'Sprint 14'.
        lowered = clean.lower()
        slug_lower = sprint_id.lower()
        for row in conn.execute("SELECT id, name FROM sprints").fetchall():
            if row["id"].lower() in (lowered, slug_lower) or row["name"].lower() in (lowered, slug_lower):
                raise HTTPException(
                    status_code=409, detail=f"Sprint already exists: {clean}"
                )
        try:
            conn.execute(
                "INSERT INTO sprints (id, name, start_date, length_days, status) "
                "VALUES (?, ?, ?, ?, 'planned')",
                (sprint_id, clean, start_date, length_days),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(
                status_code=409, detail=f"Sprint id already exists: {sprint_id}"
            )
        row = conn.execute("SELECT * FROM sprints WHERE id = ?", (sprint_id,)).fetchone()
        return row_to_sprint(row)


def activate_sprint(
    sprint_id: str, db_path: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """Activate a sprint, demoting any other active to 'planned'. 400 if closed.

    Activation snapshots the commitment (D-M1): committed_points_snapshot
    is set to the current membership points sum, so later moves can never
    rewrite what was committed. Re-activating the already-active sprint is
    still a no-op and does NOT re-snapshot mid-sprint.
    """
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM sprints WHERE id = ?", (sprint_id,)).fetchone()
        if row is None:
            return None
        if row["status"] == "closed":
            raise HTTPException(status_code=400, detail="Cannot activate a closed sprint")
        if row["status"] != "active":
            conn.execute(
                "UPDATE sprints SET status = 'planned' WHERE status = 'active' AND id != ?",
                (sprint_id,),
            )
            conn.execute("UPDATE sprints SET status = 'active' WHERE id = ?", (sprint_id,))
            _migrate_sprint_commitment_snapshot(conn)
            snap = conn.execute(
                "SELECT COALESCE(SUM(points), 0) FROM tasks WHERE sprint = ?",
                (sprint_id,),
            ).fetchone()[0]
            conn.execute(
                "UPDATE sprints SET committed_points_snapshot = ? WHERE id = ?",
                (int(snap or 0), sprint_id),
            )
            row = conn.execute(
                "SELECT * FROM sprints WHERE id = ?", (sprint_id,)
            ).fetchone()
        return row_to_sprint(row)


def _move_unfinished_tasks(
    conn: sqlite3.Connection, sprint_id: str, target: str
) -> List[str]:
    """Shared move: re-point unfinished tasks (status != 'done') in
    `sprint_id` at `target`, preserving status/points/assignees/tags.
    Returns the moved task ids (ascending). Used by both close-with-rollover
    and the standalone rollover endpoint."""
    ids = [
        r["id"]
        for r in conn.execute(
            "SELECT id FROM tasks WHERE sprint = ? AND status != 'done' ORDER BY id ASC",
            (sprint_id,),
        ).fetchall()
    ]
    if ids:
        conn.execute(
            "UPDATE tasks SET sprint = ? WHERE sprint = ? AND status != 'done'",
            (target, sprint_id),
        )
    return ids


def close_sprint(
    sprint_id: str,
    rollover_to: Optional[str] = None,
    db_path: Optional[str] = None,
    actor: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Close a sprint.

    Unfinished tasks (status != 'done') move to the `rollover_to` sprint
    (must exist and not be closed, 400 otherwise) keeping their status, or
    drop to status='backlog' when no target is given. Returns
    {closed, moved, to}.

    Activity: each moved task gets a post-commit 'rollover' entry (or a
    status entry when dropping to backlog), with the task's points at move
    time stamped into the entry (D-M3). Logging is guarded and never
    breaks the close; actor is the JWT user dict (None -> 'System').
    """
    target = rollover_to.strip() if isinstance(rollover_to, str) else None
    if not target:
        target = None
    moved: List[tuple] = []
    with get_conn(db_path) as conn:
        # HG-08: converge BEFORE the target check — a window-ended target
        # still stored non-closed must read as closed here.
        _converge_sprint_statuses(conn)
        row = conn.execute("SELECT id FROM sprints WHERE id = ?", (sprint_id,)).fetchone()
        if row is None:
            return None
        if target is not None:
            dest = conn.execute(
                "SELECT status FROM sprints WHERE id = ?", (target,)
            ).fetchone()
            if dest is None:
                raise HTTPException(
                    status_code=400, detail=f"Unknown rollover sprint: {target}"
                )
            if target == sprint_id or dest["status"] == "closed":
                raise HTTPException(
                    status_code=400,
                    detail=f"Cannot roll over to closed sprint: {target}",
                )
        unfinished = conn.execute(
            "SELECT id, status, points FROM tasks WHERE sprint = ? AND status != 'done'", (sprint_id,)
        ).fetchall()
        if target is not None:
            moved_ids = _move_unfinished_tasks(conn, sprint_id, target)
        else:
            moved_ids = [
                r["id"]
                for r in conn.execute(
                    "SELECT id FROM tasks WHERE sprint = ? AND status != 'done'",
                    (sprint_id,),
                ).fetchall()
            ]
            conn.execute(
                "UPDATE tasks SET status = 'backlog' WHERE sprint = ? AND status != 'done'",
                (sprint_id,),
            )
        conn.execute("UPDATE sprints SET status = 'closed' WHERE id = ?", (sprint_id,))
        moved = [(r["id"], r["status"], r["points"]) for r in unfinished]
        result = {"closed": sprint_id, "moved": len(unfinished), "to": target}
    # Post-commit trail entries (guarded inside log_activity_many).
    if target is not None:
        log_activity_many(
            [
                {
                    "task_id": task_id,
                    "actor": actor,
                    "action": ACTIVITY_ACTION_ROLLOVER,
                    "field": "sprint",
                    "old_value": sprint_id,
                    "new_value": target,
                    "points": pts,
                }
                for task_id, _old_status, pts in moved
            ],
            db_path=db_path,
        )
    else:
        log_activity_many(
            [
                {
                    "task_id": task_id,
                    "actor": actor,
                    "action": ACTIVITY_ACTION_UPDATED,
                    "field": "status",
                    "old_value": old_status,
                    "new_value": "backlog",
                }
                for task_id, old_status, _pts in moved
            ],
            db_path=db_path,
        )
    return result


def rollover_sprint(
    sprint_id: str,
    target: Optional[str],
    db_path: Optional[str] = None,
    actor: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """One-click rollover: move unfinished tasks to another sprint.

    Moves ONLY tasks currently in `sprint_id` with status != 'done' to the
    target sprint, preserving every task's status/points/assignees/tags.
    Neither sprint's status changes (unlike close). Returns
    {moved, task_ids, from, to}.

    Errors: unknown source/target sprint -> 404 (None for source, 404 for
    target); missing/blank/same-as-source/non-sprint target -> 422;
    closed target -> 400 (mirrors close_sprint). Rollover FROM a closed
    source stays allowed: it is the escape hatch that moves tasks out of
    a sprint that was closed around them. Each move entry stamps the
    task's points at move time (D-M3).
    """
    clean = target.strip() if isinstance(target, str) else ""
    if not clean:
        raise HTTPException(status_code=422, detail="target_sprint must not be blank")
    if clean == sprint_id:
        raise HTTPException(
            status_code=422, detail="target_sprint must differ from the source sprint"
        )
    # Pseudo-sprints (Backlog) are never valid rollover targets: 422, not 404.
    if clean.lower() == "backlog":
        raise HTTPException(
            status_code=422, detail=f"Unknown rollover sprint: {clean} (not a real sprint)"
        )
    with get_conn(db_path) as conn:
        # HG-08: converge BEFORE the target check (mirrors close_sprint).
        _converge_sprint_statuses(conn)
        row = conn.execute("SELECT id FROM sprints WHERE id = ?", (sprint_id,)).fetchone()
        if row is None:
            return None
        dest = conn.execute("SELECT id, status FROM sprints WHERE id = ?", (clean,)).fetchone()
        if dest is None:
            raise HTTPException(status_code=404, detail=f"Sprint not found: {clean}")
        if dest["status"] == "closed":
            raise HTTPException(
                status_code=400,
                detail=f"Cannot roll over to closed sprint: {clean}",
            )
        # D-M3: capture move-time points BEFORE the re-point (points are
        # preserved by the move, but the pre-move read is the honest stamp).
        points_by_id = {
            r["id"]: r["points"]
            for r in conn.execute(
                "SELECT id, points FROM tasks WHERE sprint = ? AND status != 'done'",
                (sprint_id,),
            ).fetchall()
        }
        ids = _move_unfinished_tasks(conn, sprint_id, clean)
    # Post-commit trail entries (guarded inside log_activity_many).
    log_activity_many(
        [
            {
                "task_id": task_id,
                "actor": actor,
                "action": ACTIVITY_ACTION_ROLLOVER,
                "field": "sprint",
                "old_value": sprint_id,
                "new_value": clean,
                "points": points_by_id.get(task_id),
            }
            for task_id in ids
        ],
        db_path=db_path,
    )
    return {"moved": len(ids), "task_ids": ids, "from": sprint_id, "to": clean}


def _sprint_load(
    conn: sqlite3.Connection, sprint_id: str
) -> List[Dict[str, Any]]:
    """Per-assignee load for a sprint: [{type, id, name, assigned_points, capacity}].

    assigned_points sums the points of every task CURRENTLY in the sprint per
    assignee (members and login users alike; multi-assignee tasks credit full
    points to each assignee). capacity joins the member's team capacity where
    the assignee matches a member — None for users and whenever no member
    capacity is stored (the read is PRAGMA-guarded and NULL-safe: legacy
    files without team_members.capacity_points yield None, a bare `capacity`
    column is honored only as a legacy fallback, and an explicit 0 stays 0 —
    never confused with None, and never a divisor here).

    Ghost-free: assignee rows whose member/user row is gone are skipped.
    Sorted by name (case-insensitive) for a deterministic response order.
    """
    member_cols = [r[1] for r in conn.execute("PRAGMA table_info(team_members)").fetchall()]
    capacities: Dict[str, Any] = {}
    # D-M9: capacity_points is the shipped column; a bare `capacity` column
    # (forward-compat probe shape) is honored only as a legacy fallback.
    cap_col = (
        "capacity_points" if "capacity_points" in member_cols
        else "capacity" if "capacity" in member_cols
        else None
    )
    if cap_col is not None:
        for r in conn.execute(f"SELECT id, {cap_col} FROM team_members").fetchall():
            capacities[str(r["id"])] = r[cap_col]
    rows = conn.execute(
        """
        SELECT ta.member_id, ta.user_id, t.points,
               m.name AS member_name, u.name AS user_name
        FROM task_assignees ta
        JOIN tasks t ON t.id = ta.task_id
        LEFT JOIN team_members m ON m.id = ta.member_id
        LEFT JOIN users u ON u.id = ta.user_id
        WHERE t.sprint = ?
        """,
        (sprint_id,),
    ).fetchall()
    by_key: Dict[tuple, Dict[str, Any]] = {}
    for r in rows:
        if r["member_id"] is not None:
            if r["member_name"] is None:
                continue  # dangling member: ghost-free skip
            key = ("member", str(r["member_id"]))
            name = str(r["member_name"])
            ident: Any = str(r["member_id"])
            capacity = capacities.get(str(r["member_id"]))
        else:
            if r["user_name"] is None:
                continue  # dangling user: ghost-free skip
            key = ("user", int(r["user_id"]))
            name = str(r["user_name"])
            ident = int(r["user_id"])
            capacity = None
        entry = by_key.get(key)
        if entry is None:
            entry = {
                "type": key[0],
                "id": ident,
                "name": name,
                "assigned_points": 0,
                "capacity": capacity,
            }
            by_key[key] = entry
        entry["assigned_points"] += int(r["points"] or 0)
    return sorted(by_key.values(), key=lambda e: str(e["name"]).lower())


def get_sprint_report(
    sprint_id: str, db_path: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """Read-only per-sprint summary: header + totals + completed / moved / remaining.

    - header: live sprint row (id, name, dates, status) via row_to_sprint.
    - totals: tasks + points CURRENTLY in this sprint.
    - completed: currently-done tasks in this sprint (count + points + rows).
    - movedOut: tasks with a trail entry field='sprint' whose old_value is this
      sprint; movedIn: entries whose new_value is this sprint. Rows carry the
      task's LIVE id/title/status/current-sprint plus the from/to sprint
      refs of the latest matching entry (callers resolve refs to live names);
      points prefer the entry's D-M3 move-time stamp when present, else the
      live points (legacy NULL-stamp entries).
    - remainingUnfinished: tasks currently in this sprint with status != 'done'.
    - committed_points / completed_points: commitment stats — committed
      prefers the D-M1 activation snapshot when set, else the live all-points
      sum (legacy NULL snapshots); completed is done points currently in
      this sprint; load: per-assignee
      [{type, id, name, assigned_points, capacity}] (see _sprint_load).

    Dedupe rule (documented for the frontend + tests): one row per task per
    list — the LATEST matching trail entry wins (max task_activity.id). A task
    moved out then back in appears in BOTH lists honestly: it genuinely left
    (an old_value match) and genuinely arrived (a new_value match).

    Deleted tasks (trail outlives the row — no FK) still appear in the moved
    lists with title=task id, status/sprint=None; their points are the
    move-time stamp when the entry has one, else 0. Unknown sprint -> None
    (the router maps it to 404).
    """
    with get_conn(db_path) as conn:
        conn.executescript(TASK_ACTIVITY_DDL)
        _migrate_task_activity_points(conn)
        _migrate_sprint_commitment_snapshot(conn)
        row = conn.execute("SELECT * FROM sprints WHERE id = ?", (sprint_id,)).fetchone()
        if row is None:
            return None
        sprint = row_to_sprint(row)

        current = conn.execute(
            "SELECT id, title, status, points, sprint FROM tasks "
            "WHERE sprint = ? ORDER BY id ASC",
            (sprint_id,),
        ).fetchall()
        current_rows = [
            {
                "id": r["id"],
                "title": r["title"],
                "status": r["status"],
                "points": r["points"],
                "sprint": r["sprint"],
            }
            for r in current
        ]
        completed_rows = [t for t in current_rows if t["status"] == "done"]
        remaining_rows = [t for t in current_rows if t["status"] != "done"]

        # HG-19: bounded to the newest SPRINT_REPORT_TRAIL_LIMIT sprint-field
        # entries. The scan fetches DESC (newest first) so the cap keeps the
        # freshest moves, then re-sorts ascending so the latest-wins dedupe
        # below behaves exactly as before.
        trail = conn.execute(
            "SELECT id, task_id, old_value, new_value, created_at, points FROM task_activity "
            "WHERE field = 'sprint' AND (old_value = ? OR new_value = ?) "
            "ORDER BY id DESC LIMIT ?",
            (sprint_id, sprint_id, SPRINT_REPORT_TRAIL_LIMIT),
        ).fetchall()
        trail = trail[::-1]
        # Latest matching entry per task per direction (ascending scan: later
        # entries overwrite earlier ones, so the max id wins).
        latest_out: Dict[str, sqlite3.Row] = {}
        latest_in: Dict[str, sqlite3.Row] = {}
        for entry in trail:
            if entry["old_value"] == sprint_id:
                latest_out[entry["task_id"]] = entry
            if entry["new_value"] == sprint_id:
                latest_in[entry["task_id"]] = entry

        live: Dict[str, Dict[str, Any]] = {}
        moved_ids = list({*latest_out.keys(), *latest_in.keys()})
        # D-L12: chunk the IN-clause with the L14 500-batch pattern so a
        # huge move list can never breach SQLite's variable limit (legacy
        # 999-var builds included).
        for start in range(0, len(moved_ids), _ASSIGNEE_LOOKUP_CHUNK):
            batch = moved_ids[start:start + _ASSIGNEE_LOOKUP_CHUNK]
            placeholders = ",".join("?" for _ in batch)
            for r in conn.execute(
                f"SELECT id, title, status, points, sprint FROM tasks "
                f"WHERE id IN ({placeholders})",
                batch,
            ).fetchall():
                live[r["id"]] = dict(r)

        def _moved_row(task_id: str, entry: sqlite3.Row) -> Dict[str, Any]:
            task = live.get(task_id)
            # D-M3: the move-time stamp wins over live points, so editing a
            # moved task's points can never rewrite closed-sprint history.
            # Legacy entries (points NULL) fall back to live points — 0 for
            # deleted tasks, which have no live row at all.
            stamped = entry["points"]
            points = int(stamped) if stamped is not None else (task["points"] if task else 0)
            return {
                "id": task_id,
                "title": task["title"] if task else task_id,
                "status": task["status"] if task else None,
                "points": points,
                "sprint": task["sprint"] if task else None,
                "from": entry["old_value"],
                "to": entry["new_value"],
                "movedAt": entry["created_at"],
            }

        moved_out_rows = [
            _moved_row(task_id, latest_out[task_id]) for task_id in sorted(latest_out)
        ]
        moved_in_rows = [
            _moved_row(task_id, latest_in[task_id]) for task_id in sorted(latest_in)
        ]

        def _section(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
            return {
                "count": len(rows),
                "points": sum(int(r["points"] or 0) for r in rows),
                "tasks": rows,
            }

        completed_section = _section(completed_rows)
        # D-M1: committed prefers the activation snapshot when set; legacy
        # NULL snapshots (never activated since the migration) fall back to
        # the live membership sum, preserving old behavior for old rows.
        snapshot = row["committed_points_snapshot"]
        live_committed = sum(int(t["points"] or 0) for t in current_rows)
        committed_points = int(snapshot) if snapshot is not None else live_committed
        return {
            "sprint": sprint,
            "totals": {
                "tasks": len(current_rows),
                "points": sum(int(t["points"] or 0) for t in current_rows),
            },
            # Commitment stats (P0): committed = activation snapshot when set
            # (else all points currently in the sprint), completed = done
            # points; load = per-assignee assigned points + team capacity
            # (see _sprint_load).
            "committed_points": committed_points,
            "completed_points": completed_section["points"],
            "load": _sprint_load(conn, sprint_id),
            "completed": completed_section,
            "movedOut": _section(moved_out_rows),
            "movedIn": _section(moved_in_rows),
            "remainingUnfinished": _section(remaining_rows),
        }


def list_sprint_velocity(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Per-sprint velocity trend (read-only derivation, no schema changes).

    One entry per sprint in start_date order: id + name + date range +
    status + committed_points + completed_points + carryover_points.
    Committed/completed mirror get_sprint_report exactly (activation
    snapshot when set, else points currently in the sprint, vs done
    points); carryover is the unfinished points at close — 0 for every
    open sprint. For a closed sprint it is the union (deduped by task id,
    move-time stamped points for moved-out rows, live points for
    remaining-unfinished rows) of moved-out tasks and
    remaining-unfinished tasks, so close-with-rollover (unfinished left),
    close-without-rollover (unfinished dropped to backlog status in place),
    and move-out-then-back-before-close (present in both lists) all report
    the true unfinished-at-close points exactly once.

    Deleted-after-moving tasks contribute their move-time stamp when the
    entry has one, else 0. Unknown sprints mid-read (reset race) are
    skipped, never 500. Statuses come from list_sprints, so the usual
    date-driven convergence applies.

    Convergence side effect (D-L11): this GET persists date-true sprint
    closes — list_sprints() converges window-ended sprints to 'closed'
    (and ensures a single active) and commits that with the read. Status
    labels only: tasks are never moved and 'closed' is never resurrected.
    """
    sprints = list_sprints(db_path=db_path)
    out: List[Dict[str, Any]] = []
    for sprint in sprints:
        report = get_sprint_report(sprint["id"], db_path=db_path)
        if report is None:
            continue
        committed = int(report["committed_points"] or 0)
        completed = int(report["completed_points"] or 0)
        carryover = 0
        if sprint["status"] == "closed":
            remaining_pts = {
                t["id"]: int(t["points"] or 0)
                for t in report["remainingUnfinished"]["tasks"]
            }
            carryover = sum(remaining_pts.values())
            for moved in report["movedOut"]["tasks"]:
                if moved["id"] not in remaining_pts:
                    carryover += int(moved["points"] or 0)
        out.append(
            {
                "id": sprint["id"],
                "name": sprint["name"],
                "startDate": sprint["startDate"],
                "endDate": sprint["endDate"],
                "status": sprint["status"],
                "committed_points": committed,
                "completed_points": completed,
                "carryover_points": carryover,
            }
        )
    return out


def list_team(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_conn(db_path) as conn:
        # D-M9: NULL-safe on legacy files that predate the capacity column
        # (init_db migrates them, but direct reads must never 500).
        member_cols = [r[1] for r in conn.execute("PRAGMA table_info(team_members)").fetchall()]
        cap_select = (
            "m.capacity_points AS capacity_points"
            if "capacity_points" in member_cols
            else "NULL AS capacity_points"
        )
        rows = conn.execute(
            f"""SELECT m.id, m.name, m.role, m.color, m.user_id AS userId, {cap_select},
                      u.name AS linkName, u.email AS linkEmail
               FROM team_members m LEFT JOIN users u ON u.id = m.user_id
               ORDER BY m.rowid ASC"""
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            link_name = d.pop("linkName", None)
            link_email = d.pop("linkEmail", None)
            # Only surface linkedUser when the JOIN actually found a user row
            # (dangling user_id must render as a ghost-free null, not {None}).
            d["linkedUser"] = (
                {"name": link_name, "email": link_email}
                if link_name is not None
                else None
            )
            out.append(d)
        return out


def list_tasks(
    sprint: Optional[str] = None,
    status: Optional[str] = None,
    priority: Optional[str] = None,
    assignee_id: Optional[str] = None,
    assignee_user_id: Optional[int] = None,
    search: Optional[str] = None,
    limit: Optional[int] = None,
    offset: Optional[int] = None,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    clauses: List[str] = []
    params: List[Any] = []
    if sprint and sprint != "all":
        if sprint == "Backlog":
            clauses.append("(t.sprint = 'Backlog' OR t.status = 'backlog')")
        else:
            clauses.append("t.sprint = ?")
            params.append(sprint)
    if status and status != "all":
        clauses.append("t.status = ?")
        params.append(status)
    if priority and priority != "all":
        clauses.append("t.priority = ?")
        params.append(priority)
    if assignee_id and assignee_id != "all":
        clauses.append(
            "EXISTS (SELECT 1 FROM task_assignees ta "
            "WHERE ta.task_id = t.id AND ta.member_id = ?)"
        )
        params.append(assignee_id)
    if assignee_user_id is not None:
        clauses.append(
            "EXISTS (SELECT 1 FROM task_assignees ta "
            "WHERE ta.task_id = t.id AND ta.user_id = ?)"
        )
        params.append(assignee_user_id)
    if search and search.strip():
        # L1: escape LIKE wildcards so a literal %/_ in the query matches
        # only itself (params were always bound — never injectable — but an
        # unescaped % over-matched, e.g. search "%" returned every task).
        escaped = (
            search.strip()
            .replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        like = f"%{escaped}%"
        clauses.append(
            "(t.id LIKE ? ESCAPE '\\' OR t.title LIKE ? ESCAPE '\\' "
            "OR t.description LIKE ? ESCAPE '\\' "
            "OR EXISTS (SELECT 1 FROM task_tags tt JOIN tags g ON g.id = tt.tag_id "
            "WHERE tt.task_id = t.id AND g.name LIKE ? ESCAPE '\\'))"
        )
        params.extend([like, like, like, like])

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    # HG-19: bounded page (default 200, max 1000). Manual-rank order: rank
    # NULLS LAST (unranked legacy rows fall back to rowid), then rowid ASC
    # so pages are stable across requests.
    lim, off = clamp_tasks_page(limit, offset)
    sql = f"""SELECT t.* FROM tasks t
              {where} ORDER BY t.rank NULLS LAST, t.rowid ASC LIMIT ? OFFSET ?"""
    params.extend([lim, off])
    with get_conn(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
        task_ids = [r["id"] for r in rows]
        assignee_map = assignees_by_task(conn, task_ids)
        tag_map = tags_by_task(conn, task_ids)
        link_map = link_payloads_for_tasks(conn, task_ids)
        return [
            row_to_task(
                r,
                assignee_map.get(r["id"], []),
                tag_map.get(r["id"], []),
                link_map.get(r["id"]),
            )
            for r in rows
        ]


def list_user_directory(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Login-user directory for task assignment: [{id, name, email}], by name."""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            "SELECT id, name, email FROM users ORDER BY name COLLATE NOCASE ASC"
        ).fetchall()
        return [dict(r) for r in rows]


def parse_user_id(raw: Any) -> Optional[int]:
    """Coerce a candidate user id to int, or None when not a plain integer.

    HG-13: accepts ints and integer strings ("3" still converts); rejects
    bools, floats (even integral ones — ids must be JSON integers, never
    silently truncated via int()), decimal strings ("2.5"), and every
    other type. Callers decide the failure mode (400 on the task
    endpoints, warn+skip on import).
    """
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        return None
    if isinstance(raw, str):
        if re.fullmatch(r"\s*[+-]?\d+\s*", raw):
            try:
                return int(raw)
            except ValueError:
                return None
        return None
    return None


def is_numeric_non_integer(raw: Any) -> bool:
    """True for floats and decimal-looking strings ("2.5", "2e3", "3.0").

    HG-13: distinguishes malformed-but-numeric ids (400 "Invalid assignee
    user id") from pure garbage like "abc" (keeps the long-standing
    400 "Unknown assignee user id").
    """
    if isinstance(raw, bool):
        return False
    if isinstance(raw, float):
        return True
    if isinstance(raw, str):
        s = raw.strip()
        if not s or re.fullmatch(r"[+-]?\d+", s):
            return False
        try:
            float(s)
            return True
        except ValueError:
            return False
    return False


def validate_assignees(
    conn: sqlite3.Connection, assignees: Optional[List[Any]]
) -> List[tuple]:
    """Validate a TaskPayload assignees list; 400 on unknown ids or >10.

    Returns normalized [(type, id), ...] deduped (order-preserving):
    member ids as str, user ids as int. None/[] clears: OK.
    """
    if not assignees:
        return []
    if len(assignees) > MAX_ASSIGNEES:
        raise HTTPException(
            status_code=400,
            detail=f"Too many assignees: max {MAX_ASSIGNEES}",
        )
    normalized: List[tuple] = []
    seen = set()
    for entry in assignees:
        if isinstance(entry, dict):
            kind, raw_id = entry.get("type"), entry.get("id")
        else:  # pydantic AssigneeInput (or any attr-style) model
            kind, raw_id = getattr(entry, "type", None), getattr(entry, "id", None)
        if kind == "member":
            member_id = str(raw_id).strip() if raw_id is not None else ""
            if not member_id or (
                conn.execute(
                    "SELECT 1 FROM team_members WHERE id = ?", (member_id,)
                ).fetchone()
                is None
            ):
                raise HTTPException(
                    status_code=400, detail=f"Unknown assignee member id: {raw_id!r}"
                )
            key = ("member", member_id)
        elif kind == "user":
            # M5: JSON true/false must never coerce to user id 1/0 via int()
            # (id 1 is the admin). Numeric strings like "3" still convert.
            if isinstance(raw_id, bool):
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid assignee user id: {raw_id!r} (boolean is not a user id)",
                )
            # HG-13: floats / decimal strings must never truncate via int()
            # (2.5 silently became user 2); they are malformed, not unknown.
            if is_numeric_non_integer(raw_id):
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid assignee user id: {raw_id!r} (expected an integer)",
                )
            user_id = parse_user_id(raw_id)
            if user_id is None:
                raise HTTPException(
                    status_code=400, detail=f"Unknown assignee user id: {raw_id!r}"
                )
            if (
                conn.execute(
                    "SELECT 1 FROM users WHERE id = ?", (user_id,)
                ).fetchone()
                is None
            ):
                raise HTTPException(
                    status_code=400, detail=f"Unknown assignee user id: {raw_id!r}"
                )
            key = ("user", user_id)
        else:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid assignee type: {kind!r} (expected 'member' or 'user')",
            )
        if key not in seen:
            seen.add(key)
            normalized.append(key)
    return normalized


def set_task_assignees(
    conn: sqlite3.Connection, task_id: str, normalized: List[tuple]
) -> None:
    """Replace a task's join-table assignee rows (full replacement)."""
    conn.execute("DELETE FROM task_assignees WHERE task_id = ?", (task_id,))
    for kind, ident in normalized:
        if kind == "member":
            conn.execute(
                "INSERT OR IGNORE INTO task_assignees (task_id, member_id, user_id) "
                "VALUES (?, ?, NULL)",
                (task_id, ident),
            )
        else:
            conn.execute(
                "INSERT OR IGNORE INTO task_assignees (task_id, member_id, user_id) "
                "VALUES (?, NULL, ?)",
                (task_id, ident),
            )


TASK_TAGS_SQL = """
    SELECT tt.task_id, g.name AS tag_name
    FROM task_tags tt
    JOIN tags g ON g.id = tt.tag_id
"""


def tags_by_task(
    conn: sqlite3.Connection, task_ids: List[str]
) -> Dict[str, List[str]]:
    """Batch-fetch canonical tag names for many tasks (JOIN query, chunked).

    Names sort NOCASE for a deterministic response order. Mirrors
    assignees_by_task (dangling links are impossible: both FKs CASCADE).
    """
    out: Dict[str, List[str]] = {tid: [] for tid in task_ids}
    if not task_ids:
        return out
    unique: List[str] = list(dict.fromkeys(task_ids))
    for start in range(0, len(unique), _ASSIGNEE_LOOKUP_CHUNK):
        batch = unique[start:start + _ASSIGNEE_LOOKUP_CHUNK]
        placeholders = ",".join("?" for _ in batch)
        rows = conn.execute(
            TASK_TAGS_SQL
            + f" WHERE tt.task_id IN ({placeholders})"
            + " ORDER BY g.name COLLATE NOCASE ASC",
            batch,
        ).fetchall()
        for r in rows:
            out.setdefault(r["task_id"], []).append(str(r["tag_name"]))
    return out


def tags_for_task(conn: sqlite3.Connection, task_id: str) -> List[str]:
    """Canonical tag names for a single task (sorted, [] when none)."""
    return tags_by_task(conn, [task_id]).get(task_id, [])


# ---------- task links: subtasks (directed) + related (undirected) ----------

TASK_LINK_SUBTASK = "subtask"
TASK_LINK_RELATED = "related"
TASK_LINK_KINDS = (TASK_LINK_SUBTASK, TASK_LINK_RELATED)


def _require_task(conn: sqlite3.Connection, task_id: str) -> None:
    row = conn.execute("SELECT id FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Task not found")


def _subtask_reaches(conn: sqlite3.Connection, start_id: str, target_id: str) -> bool:
    """True if target is reachable from start following subtask edges (BFS)."""
    seen, stack = set(), [start_id]
    while stack:
        cur = stack.pop()
        if cur == target_id:
            return True
        if cur in seen:
            continue
        seen.add(cur)
        for r in conn.execute(
            "SELECT linked_task_id FROM task_links WHERE task_id = ? AND kind = 'subtask'",
            (cur,),
        ).fetchall():
            stack.append(r["linked_task_id"])
    return False


def add_task_link(
    conn: sqlite3.Connection, task_id: str, linked_id: str, kind: str
) -> Dict[str, str]:
    """Link two tasks. Idempotent: re-adding returns the existing link."""
    if kind not in TASK_LINK_KINDS:
        raise HTTPException(
            status_code=422, detail="kind must be 'subtask' or 'related'"
        )
    if task_id == linked_id:
        raise HTTPException(status_code=422, detail="A task cannot link to itself")
    _require_task(conn, task_id)
    _require_task(conn, linked_id)
    if kind == TASK_LINK_SUBTASK and _subtask_reaches(conn, linked_id, task_id):
        raise HTTPException(
            status_code=422, detail="Subtask link would create a cycle"
        )
    # HG-07: single-parent guard — the parent read is LIMIT 1 (arbitrary),
    # so a second subtask parent must not insert. Re-adding the IDENTICAL
    # link stays idempotent (falls through to INSERT OR IGNORE below).
    if kind == TASK_LINK_SUBTASK:
        parent = conn.execute(
            "SELECT task_id FROM task_links WHERE linked_task_id = ? AND kind = 'subtask'",
            (linked_id,),
        ).fetchone()
        if parent is not None and parent["task_id"] != task_id:
            raise HTTPException(
                status_code=422,
                detail=f"Task already has a subtask parent: {parent['task_id']}",
            )
    if kind == TASK_LINK_RELATED and linked_id < task_id:
        task_id, linked_id = linked_id, task_id  # canonical order: one row per pair
    conn.execute(
        "INSERT OR IGNORE INTO task_links (task_id, linked_task_id, kind) VALUES (?, ?, ?)",
        (task_id, linked_id, kind),
    )
    return {"task_id": task_id, "linked_task_id": linked_id, "kind": kind}


def remove_task_link(
    conn: sqlite3.Connection, task_id: str, linked_id: str, kind: str
) -> bool:
    """Remove a link. Returns True when a row was deleted (idempotent)."""
    if kind not in TASK_LINK_KINDS:
        raise HTTPException(
            status_code=422, detail="kind must be 'subtask' or 'related'"
        )
    if kind == TASK_LINK_RELATED and linked_id < task_id:
        task_id, linked_id = linked_id, task_id
    cur = conn.execute(
        "DELETE FROM task_links WHERE task_id = ? AND linked_task_id = ? AND kind = ?",
        (task_id, linked_id, kind),
    )
    return cur.rowcount > 0


def links_for_task(conn: sqlite3.Connection, task_id: str) -> Dict[str, Any]:
    """{'parent': id|None, 'subtasks': [ids...], 'related': [ids...]}."""
    parent = conn.execute(
        "SELECT task_id FROM task_links WHERE linked_task_id = ? AND kind = 'subtask' LIMIT 1",
        (task_id,),
    ).fetchone()
    subtasks = [
        r["linked_task_id"]
        for r in conn.execute(
            "SELECT linked_task_id FROM task_links WHERE task_id = ? AND kind = 'subtask' ORDER BY rowid",
            (task_id,),
        ).fetchall()
    ]
    related = [
        r["id"]
        for r in conn.execute(
            """SELECT linked_task_id AS id FROM task_links WHERE task_id = ? AND kind = 'related'
               UNION SELECT task_id AS id FROM task_links WHERE linked_task_id = ? AND kind = 'related'
               ORDER BY id""",
            (task_id, task_id),
        ).fetchall()
    ]
    return {
        "parent": parent["task_id"] if parent else None,
        "subtasks": subtasks,
        "related": related,
    }


def link_summaries(
    conn: sqlite3.Connection, task_ids: List[str]
) -> Dict[str, Dict[str, Any]]:
    """{id: {id, title, status, points}} for existing ids (chunked queries).

    HG-18: the batched link payloads can pass thousands of ids; chunk like
    the other *_by_task lookups so one call can never breach SQLite's
    bind-variable limit. Single query for lists under the chunk size.
    """
    out: Dict[str, Dict[str, Any]] = {}
    if not task_ids:
        return out
    unique: List[str] = list(dict.fromkeys(task_ids))
    for start in range(0, len(unique), _ASSIGNEE_LOOKUP_CHUNK):
        batch = unique[start:start + _ASSIGNEE_LOOKUP_CHUNK]
        placeholders = ",".join("?" for _ in batch)
        for r in conn.execute(
            f"SELECT id, title, status, points FROM tasks WHERE id IN ({placeholders})",
            batch,
        ).fetchall():
            out[str(r["id"])] = {
                "id": r["id"],
                "title": r["title"],
                "status": r["status"],
                "points": r["points"],
            }
    return out


def list_task_links(conn: sqlite3.Connection) -> List[Dict[str, str]]:
    """Every link as {from, to, kind}, sorted (board-export shape)."""
    return [
        {"from": r["task_id"], "to": r["linked_task_id"], "kind": r["kind"]}
        for r in conn.execute(
            "SELECT task_id, linked_task_id, kind FROM task_links "
            "ORDER BY task_id, linked_task_id, kind"
        ).fetchall()
    ]


def set_task_tags(
    conn: sqlite3.Connection, task_id: str, canonical_names: List[str]
) -> None:
    """Replace a task's join-table tag rows (full replacement).

    Names must already be canonical (see validate_tags); the lookup resolves
    them to tag ids for storage.
    """
    conn.execute("DELETE FROM task_tags WHERE task_id = ?", (task_id,))
    for name in canonical_names:
        row = conn.execute(
            "SELECT id FROM tags WHERE name = ? COLLATE NOCASE", (name,)
        ).fetchone()
        if row is not None:
            conn.execute(
                "INSERT OR IGNORE INTO task_tags (task_id, tag_id) VALUES (?, ?)",
                (task_id, row["id"]),
            )


# ---------- per-task activity trail ----------

# Actions stored in task_activity.action. 'updated' always carries a field;
# 'rollover' carries field='sprint'; 'created'/'deleted' carry field=NULL.
ACTIVITY_ACTION_CREATED = "created"
ACTIVITY_ACTION_UPDATED = "updated"
ACTIVITY_ACTION_ROLLOVER = "rollover"
ACTIVITY_ACTION_DELETED = "deleted"
ACTIVITY_ACTION_LINK = "link"
ACTIVITY_ACTION_COMMENTED = "commented"

# Task-dict fields diffed for the trail (PUT /tasks/{id}). Only fields whose
# value actually changed produce rows — unchanged fields log nothing.
ACTIVITY_TRACKED_FIELDS = (
    "title", "description", "status", "priority", "sprint",
    "points", "dueDate", "assignees", "tags",
)


def _actor_triplet(actor: Optional[Dict[str, Any]]) -> tuple:
    """(actor_id, actor_name, actor_email) from a JWT user dict (or System)."""
    if not actor:
        return (None, "System", "")
    return (
        actor.get("id"),
        str(actor.get("name") or ""),
        str(actor.get("email") or ""),
    )


def _assignee_sort_key(entry: Dict[str, Any]) -> tuple:
    return (str(entry.get("type") or ""), str(entry.get("id") or ""))


def _assignee_names(assignees: Any) -> List[str]:
    """Deterministic display-name snapshot for an assignees array."""
    if not isinstance(assignees, list):
        return []
    names = [
        str(a.get("name") or a.get("id") or "?")
        for a in sorted(
            (a for a in assignees if isinstance(a, dict)),
            key=_assignee_sort_key,
        )
    ]
    return names


def _activity_store_value(field: str, value: Any) -> Optional[str]:
    """Stored old/new string for a tracked field (JSON for list fields)."""
    if field == "assignees":
        return json.dumps(_assignee_names(value))
    if field == "tags":
        items = sorted(str(v) for v in value) if isinstance(value, list) else []
        return json.dumps(items)
    if value is None:
        return None
    return str(value)


def _activity_compare_key(field: str, value: Any) -> Any:
    """Equality key for diffing (identity-based for assignees/tags)."""
    if field == "assignees" and isinstance(value, list):
        return sorted(
            (str(a.get("type") or ""), str(a.get("id") or ""))
            for a in value
            if isinstance(a, dict)
        )
    if field == "tags" and isinstance(value, list):
        return sorted(str(v) for v in value)
    if field == "points":
        try:
            return int(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return value
    if isinstance(value, str):
        return value.strip()
    return value


def diff_tasks(
    before: Dict[str, Any], after: Dict[str, Any]
) -> List[tuple]:
    """Field diffs between two task dicts: [(field, old, new), ...].

    Only ACTIVITY_TRACKED_FIELDS are compared and only changed fields are
    returned; old/new are the stored string forms (JSON for list fields).
    """
    diffs: List[tuple] = []
    for field in ACTIVITY_TRACKED_FIELDS:
        old_raw = before.get(field)
        new_raw = after.get(field)
        if _activity_compare_key(field, old_raw) != _activity_compare_key(field, new_raw):
            diffs.append(
                (
                    field,
                    _activity_store_value(field, old_raw),
                    _activity_store_value(field, new_raw),
                )
            )
    return diffs


def log_activity(
    task_id: str,
    *,
    actor: Optional[Dict[str, Any]] = None,
    action: str,
    field: Optional[str] = None,
    old_value: Optional[str] = None,
    new_value: Optional[str] = None,
    points: Optional[int] = None,
    db_path: Optional[str] = None,
) -> None:
    """Log one activity entry for a task. The single reusable helper.

    Opens its own connection and MUST be called only after the caller's
    mutation has committed — logging never participates in (and therefore
    can never roll back or break) the task mutation itself. Never raises:
    any failure is swallowed with a warning so a logging outage degrades
    to a missing trail entry, not a failed request. Actor comes from the
    JWT user dict (id/name/email); None renders as 'System'. points is the
    D-M3 move-time stamp (sprint-move entries only; None otherwise).
    """
    log_activity_many(
        [
            {
                "task_id": task_id,
                "actor": actor,
                "action": action,
                "field": field,
                "old_value": old_value,
                "new_value": new_value,
                "points": points,
            }
        ],
        db_path=db_path,
    )


def log_activity_many(entries: List[Dict[str, Any]], db_path: Optional[str] = None) -> None:
    """Batch variant of log_activity (one connection, same never-raise guard).

    Entries may carry "points" (D-M3 move-time stamp); the column is
    ensured just before the insert so legacy DBs that never ran init_db
    still log (with the stamp) instead of failing.
    """
    if not entries:
        return
    try:
        with get_conn(db_path) as conn:
            conn.executescript(TASK_ACTIVITY_DDL)
            _migrate_task_activity_points(conn)
            for entry in entries:
                actor_id, actor_name, actor_email = _actor_triplet(entry.get("actor"))
                conn.execute(
                    """
                    INSERT INTO task_activity
                        (task_id, actor_id, actor_name, actor_email,
                         action, field, old_value, new_value, points)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry.get("task_id"),
                        actor_id,
                        actor_name,
                        actor_email,
                        entry.get("action"),
                        entry.get("field"),
                        entry.get("old_value"),
                        entry.get("new_value"),
                        entry.get("points"),
                    ),
                )
    except Exception:
        logger.warning("task_activity logging failed; mutation result kept", exc_info=True)


def list_task_activity(
    task_id: str, db_path: Optional[str] = None
) -> List[Dict[str, Any]]:
    """A task's activity trail, newest first. Never 404s: legacy tasks and
    unknown ids simply return [] (no fabricated backfill).

    HG-19: bounded to the newest TASK_ACTIVITY_LIMIT entries — a hot task's
    unbounded trail previously grew every response without limit.
    """
    with get_conn(db_path) as conn:
        conn.executescript(TASK_ACTIVITY_DDL)
        rows = conn.execute(
            """
            SELECT id, task_id, actor_id, actor_name, actor_email,
                   action, field, old_value, new_value, created_at
            FROM task_activity
            WHERE task_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (task_id, TASK_ACTIVITY_LIMIT),
        ).fetchall()
        return [
            {
                "id": r["id"],
                "taskId": r["task_id"],
                "actorId": r["actor_id"],
                "actor": r["actor_name"],
                "actorEmail": r["actor_email"],
                "action": r["action"],
                "field": r["field"],
                "oldValue": r["old_value"],
                "newValue": r["new_value"],
                "createdAt": r["created_at"],
            }
            for r in rows
        ]


# ---------- per-task comments ----------

COMMENT_SELECT = """
    SELECT c.id, c.task_id, c.author_id, c.body, c.created_at,
           u.name AS author_name, u.email AS author_email
    FROM task_comments c
    LEFT JOIN users u ON u.id = c.author_id
"""


def _row_to_comment(row: sqlite3.Row) -> Dict[str, Any]:
    # Deleted authors render as 'Unknown' (no FK on author_id, so the row
    # survives user deletion and never ghosts a null name into the UI).
    return {
        "id": row["id"],
        "taskId": row["task_id"],
        "authorId": row["author_id"],
        "author": row["author_name"] if row["author_name"] is not None else "Unknown",
        "authorEmail": row["author_email"] if row["author_email"] is not None else "",
        "body": row["body"],
        "createdAt": row["created_at"],
    }


def list_task_comments(
    task_id: str, db_path: Optional[str] = None
) -> List[Dict[str, Any]]:
    """A task's comments, oldest first (newest last). Empty when none."""
    with get_conn(db_path) as conn:
        conn.executescript(TASK_COMMENTS_DDL)
        rows = conn.execute(
            COMMENT_SELECT + "WHERE c.task_id = ? ORDER BY c.id ASC",
            (task_id,),
        ).fetchall()
        return [_row_to_comment(r) for r in rows]


def create_task_comment(
    conn: sqlite3.Connection,
    task_id: str,
    author: Dict[str, Any],
    body: str,
) -> Dict[str, Any]:
    """Insert one comment (task must exist — the router 404s first)."""
    conn.executescript(TASK_COMMENTS_DDL)
    cur = conn.execute(
        "INSERT INTO task_comments (task_id, author_id, body) VALUES (?, ?, ?)",
        (task_id, author["id"], body),
    )
    row = conn.execute(
        COMMENT_SELECT + "WHERE c.id = ?", (cur.lastrowid,)
    ).fetchone()
    # L13-style guard: the row was just inserted, but a concurrent reset
    # could have wiped it — fail loudly (503) rather than TypeErroring.
    if row is None:
        raise HTTPException(
            status_code=503, detail="Comment was lost to a concurrent reset; please retry"
        )
    return _row_to_comment(row)


# ---------- cumulative flow (GET /api/stats/flow) ----------

# task_activity rows store created_at as "YYYY-MM-DD HH:MM:SS" (datetime('now'),
# UTC); sprint windows are calendar ISO dates — day comparisons use the
# 10-char date prefix on both sides (no timezone conversion, consistent with
# how due dates / sprint dates are treated elsewhere). D-M11: the prefix is
# the UTC calendar day, and the server 'today' used for convergence (see
# _utc_today_iso) is UTC too, so creates/moves between 00:00-05:30 container-
# local time can no longer land on the wrong day.
FLOW_KNOWN_STATUSES = ("backlog", "todo", "in_progress", "in_review", "done")


def _flow_status_bucket(status: Any) -> str:
    """CFD bucket for a task status: queued todo, inprogress, review, done."""
    if status == "in_progress":
        return "inprogress"
    if status == "in_review":
        return "review"
    if status == "done":
        return "done"
    # todo + backlog (queued work) + anything unexpected land in todo.
    return "todo"


def _flow_working_days(start_date: str, length_days: int) -> List[str]:
    """Working-day window (Mon-Fri) for a sprint: length_days ISO dates.

    Mirrors sprint_end_date's weekend roll-forward: a weekend start counts
    from the following Monday as day 1, so the last day equals endDate.
    """
    current = date.fromisoformat(start_date)
    if current.weekday() == 5:  # Saturday -> Monday
        current += timedelta(days=2)
    elif current.weekday() == 6:  # Sunday -> Monday
        current += timedelta(days=1)
    days: List[str] = []
    while len(days) < length_days:
        if current.weekday() < 5:
            days.append(current.isoformat())
        current += timedelta(days=1)
    return days


def _resolve_flow_sprint(
    conn: sqlite3.Connection, ref: Optional[str]
) -> Optional[sqlite3.Row]:
    """Sprint row for an explicit id-or-name ref, else the lifecycle-active
    sprint (first open, else first by start date — the BoardApp fallback
    order). Pure reads: unlike list_sprints this never converges or persists
    statuses, so the stats endpoint stays side-effect-free.
    """
    if ref is not None and str(ref).strip() != "":
        want = str(ref).strip()
        row = conn.execute(
            "SELECT * FROM sprints WHERE id = ?", (want,)
        ).fetchone()
        if row is None:
            row = conn.execute(
                "SELECT * FROM sprints WHERE name = ? COLLATE NOCASE", (want,)
            ).fetchone()
        return row
    rows = conn.execute("SELECT * FROM sprints ORDER BY start_date ASC").fetchall()
    if not rows:
        return None
    for r in rows:
        if (r["status"] or "planned") == "active":
            return r
    for r in rows:
        if (r["status"] or "planned") != "closed":
            return r
    return rows[0]


def get_cumulative_flow(
    sprint: Optional[str] = None, db_path: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """Read-only cumulative-flow stacks for a sprint (GET /api/stats/flow).

    Returns {"sprint": <row_to_sprint>, "days": [{date, todo, inprogress,
    review, done}, ...]} across the sprint's working-day window, or None for
    an unknown sprint ref / no sprints at all (the router maps it to 404).

    Derivation (no schema changes): the population is the tasks CURRENTLY in
    the sprint; per task per day the status is the latest task_activity
    status entry on-or-before that day, else the task's current status (so
    pre-first-entry days show the live status). Tasks appear from their
    creation day (earlier days skip them); backlog counts as queued todo.
    Trail entries with an unrecognized new_value are skipped defensively so
    the last known status stands. No LIMIT: unlike the sprint report's
    newest-N scan, flow history must be complete to reconstruct early days
    (the scan is still bounded to this sprint's tasks' status rows).
    """
    with get_conn(db_path) as conn:
        conn.executescript(TASK_ACTIVITY_DDL)
        srow = _resolve_flow_sprint(conn, sprint)
        if srow is None:
            return None
        days = _flow_working_days(srow["start_date"], int(srow["length_days"]))
        tasks = conn.execute(
            "SELECT id, status, substr(created_at, 1, 10) AS created_day "
            "FROM tasks WHERE sprint = ?",
            (srow["id"],),
        ).fetchall()
        moves: Dict[str, List[tuple]] = {}
        if tasks:
            ids = [t["id"] for t in tasks]
            # D-L12: chunk the IN-clause with the L14 500-batch pattern (a
            # big sprint's population could otherwise breach SQLite's
            # variable limit on legacy builds); chunks are re-sorted in
            # Python to preserve the entry_day ASC, id ASC scan order the
            # per-day reconstruction below depends on.
            scanned: List[sqlite3.Row] = []
            for start in range(0, len(ids), _ASSIGNEE_LOOKUP_CHUNK):
                batch = ids[start:start + _ASSIGNEE_LOOKUP_CHUNK]
                placeholders = ",".join("?" for _ in batch)
                scanned.extend(
                    conn.execute(
                        "SELECT id, task_id, new_value, substr(created_at, 1, 10) AS entry_day "
                        "FROM task_activity WHERE field = 'status' "
                        f"AND task_id IN ({placeholders})",
                        batch,
                    ).fetchall()
                )
            scanned.sort(key=lambda r: (r["entry_day"] or "", r["id"]))
            for row in scanned:
                moves.setdefault(row["task_id"], []).append(
                    (row["entry_day"], row["new_value"])
                )
        day_rows: List[Dict[str, Any]] = []
        for day in days:
            counts = {"todo": 0, "inprogress": 0, "review": 0, "done": 0}
            for t in tasks:
                if (t["created_day"] or "") > day:
                    continue
                status = t["status"]
                for entry_day, new_value in moves.get(t["id"], []):
                    if entry_day is None or entry_day > day:
                        break
                    if new_value in FLOW_KNOWN_STATUSES:
                        status = new_value
                counts[_flow_status_bucket(status)] += 1
            day_rows.append({"date": day, **counts})
        return {"sprint": row_to_sprint(srow), "days": day_rows}
