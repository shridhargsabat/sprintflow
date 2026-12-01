"""Activity-driven sprint burndown (Batch 2: D-H1 backend + D-L8 clip-future).

GET /api/sprints/{sprint_id}/burndown — any authenticated role may read it;
unknown sprint refs 404 like the sprint report.

This module owns its APIRouter and imports db helpers only (it never
modifies db.py / models.py / routers / app.py — the parent wires
``burndown.router`` into the FastAPI app and Dockerfile).

Response shape::

    {
      "sprint": <row_to_sprint>,
      "days": [{"date": "YYYY-MM-DD", "remaining": int | null, "ideal": float}],
      "committedPoints": int,
      "completedPoints": int,
      "todayIndex": int,
      "onTrack": bool | null,
      "verdictReason": str,
    }

Derivation (mirrors get_cumulative_flow's rules, no schema changes):

- Window: the sprint's working-day window via db's flow helper, so the
  last day equals endDate and weekend starts roll forward identically.
- Per working day d (past or today), remaining[d] = SUM(points) of the
  tasks CURRENTLY in the sprint whose reconstructed status at d is not
  done. Status at d = latest task_activity status entry on-or-before d,
  else the task's current status. Tasks appear from their creation day
  (earlier days skip them); trail entries with an unrecognized new_value
  are skipped defensively so the last known status stands.
- Future days (day > today) report remaining=null (D-L8: never plot
  unobserved history); the Area breaks there via connectNulls={false}.
- ideal[] is the linear committed->0 line across working days
  (ideal[i] = committed * (1 - i/(n-1)); a 1-day sprint pins ideal[0] to
  committed since its start and end coincide).
- todayIndex = index of the latest window day on-or-before today
  (bisect: -1 before the sprint starts, n-1 once it ends — a weekend
  "today" lands on the last elapsed working day).
- onTrack = remaining[todayIndex] <= ideal[todayIndex]*1.1 when
  todayIndex >= 0 and committedPoints > 0, else null.

Known approximations (documented, owned by later batches):

- committedPoints is LIVE membership (tasks currently in the sprint),
  not a snapshot at activation — moving a task out shrinks the
  denominator and rewrites closed history (D-M1, Batch 4).
- Tasks with no status trail show their CURRENT status for every day
  on-or-after creation (same rule as flow): a task finished long ago
  with no trail reads done from day 1, so early-day remaining can
  understate reality. Dated trails reconstruct exactly.
- Day comparisons use the UTC date prefix of trail stamps, like flow
  (D-M11 timezone split-brain, Batch 4).
"""
from __future__ import annotations

import sqlite3
from bisect import bisect_right
from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException

import auth
import db

router = APIRouter(prefix="/api")


def _resolve_burndown_sprint(
    conn: sqlite3.Connection, ref: str
) -> Optional[sqlite3.Row]:
    """Sprint row for an id-or-name ref (id first, then case-insensitive
    name). Pure reads: like _resolve_flow_sprint this never converges or
    persists statuses, so the endpoint stays side-effect-free."""
    want = (ref or "").strip()
    if not want:
        return None
    row = conn.execute("SELECT * FROM sprints WHERE id = ?", (want,)).fetchone()
    if row is None:
        row = conn.execute(
            "SELECT * FROM sprints WHERE name = ? COLLATE NOCASE", (want,)
        ).fetchone()
    return row


def get_burndown(
    sprint_ref: str, today: Optional[str] = None, db_path: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """Burndown payload for a sprint ref, or None when unknown (router 404s).

    ``today`` overrides the wall-clock ISO day (tests); production callers
    leave it unset for date.today(). ``db_path`` overrides the database
    the same way db helpers do.
    """
    today_str = today or date.today().isoformat()
    with db.get_conn(db_path) as conn:
        conn.executescript(db.TASK_ACTIVITY_DDL)
        srow = _resolve_burndown_sprint(conn, sprint_ref)
        if srow is None:
            return None
        # Single source of truth for working-day windows (shared with flow).
        days: List[str] = db._flow_working_days(  # noqa: SLF001
            srow["start_date"], int(srow["length_days"])
        )
        tasks = conn.execute(
            "SELECT id, status, points, substr(created_at, 1, 10) AS created_day "
            "FROM tasks WHERE sprint = ?",
            (srow["id"],),
        ).fetchall()
        trail: Dict[str, List[tuple]] = {}
        if tasks:
            ids = [t["id"] for t in tasks]
            placeholders = ",".join("?" for _ in ids)
            for row in conn.execute(
                "SELECT task_id, new_value, substr(created_at, 1, 10) AS entry_day "
                "FROM task_activity WHERE field = 'status' "
                f"AND task_id IN ({placeholders}) ORDER BY entry_day ASC, id ASC",
                ids,
            ).fetchall():
                trail.setdefault(row["task_id"], []).append(
                    (row["entry_day"], row["new_value"])
                )
        committed = sum(int(t["points"] or 0) for t in tasks)
        completed = sum(
            int(t["points"] or 0) for t in tasks if t["status"] == "done"
        )
        n = len(days)
        ideal = [
            committed * (1 - i / (n - 1)) if n > 1 else float(committed)
            for i in range(n)
        ]
        day_rows: List[Dict[str, Any]] = []
        for i, day in enumerate(days):
            if day > today_str:
                remaining: Optional[int] = None
            else:
                rest = 0
                for t in tasks:
                    if (t["created_day"] or "") > day:
                        continue
                    status = t["status"]
                    for entry_day, new_value in trail.get(t["id"], []):
                        if entry_day is None or entry_day > day:
                            break
                        if new_value in db.FLOW_KNOWN_STATUSES:
                            status = new_value
                    if status != "done":
                        rest += int(t["points"] or 0)
                remaining = rest
            day_rows.append({"date": day, "remaining": remaining, "ideal": ideal[i]})
        today_index = bisect_right(days, today_str) - 1
        on_track: Optional[bool] = None
        if committed <= 0:
            reason = "No story points committed"
        elif today_index < 0:
            reason = "Sprint has not started"
        else:
            here = day_rows[today_index]["remaining"]
            target = ideal[today_index]
            # `here` is never None here: days[today_index] <= today by bisect.
            on_track = bool(here is not None and here <= target * 1.1)
            band = "within" if on_track else "above"
            reason = (
                f"{here} pts remaining vs {target:g} ideal "
                f"on day {today_index + 1} of {n} ({band} 10% band)"
            )
        return {
            "sprint": db.row_to_sprint(srow),
            "days": day_rows,
            "committedPoints": committed,
            "completedPoints": completed,
            "todayIndex": today_index,
            "onTrack": on_track,
            "verdictReason": reason,
        }


@router.get("/sprints/{sprint_id}/burndown")
def sprint_burndown(
    sprint_id: str,
    _user: Dict[str, Any] = Depends(auth.get_current_user),
) -> Dict[str, Any]:
    """Activity-driven burndown for one sprint (any authenticated role).

    Unknown sprint refs 404 like the sprint report. See get_burndown for
    the derivation rule and documented approximations.
    """
    body = get_burndown(sprint_id)
    if body is None:
        raise HTTPException(status_code=404, detail="Sprint not found")
    return body
