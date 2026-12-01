"""Bulk task operations (P2): one endpoint applying exactly one op to many tasks.

POST /api/tasks/bulk — requires tasks.edit. Body: task_ids (1..100) plus an
`op` naming the single operation and its value field:

  set_status    status:    TaskStatus
  move_sprint   sprint:    non-blank sprint name (no existence gate — same as PUT /tasks)
  set_priority  priority:  TaskPriority
  add_tag       tag:       existing tag name (400 when unknown)
  set_assignees assignees: assignee refs, [] clears (400 when unknown)

Atomicity: every id is checked BEFORE any write — unknown ids yield a 404
listing the missing ids with zero rows touched. Op values are validated up
front too, so per-item failures are impossible by design and the response is
just {applied_ids, count}. One 'updated' activity entry per task is logged
via db.log_activity_many after the mutation commits (guarded; never breaks
the request).

Self-contained router: no new tables, no edits to shared modules — the app
wires this router in app.py (see backend/tests/test_bulk.py for the guard
that tolerates both wired and unwired states).
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

import auth
import db
from models import AssigneeInput, PriorityType, StatusType

router = APIRouter(prefix="/api")

BulkOp = Literal["set_status", "move_sprint", "set_priority", "add_tag", "set_assignees"]

MAX_BULK_IDS = 100

# op -> its single required value field (exactly-one-op enforcement).
_OP_VALUE_FIELD: Dict[str, str] = {
    "set_status": "status",
    "move_sprint": "sprint",
    "set_priority": "priority",
    "add_tag": "tag",
    "set_assignees": "assignees",
}


class BulkPayload(BaseModel):
    # No min_length: an empty list must 400 (router check), not 422.
    # max_length=100: 101+ ids 422 via pydantic.
    task_ids: List[str] = Field(..., max_length=100)
    op: BulkOp
    status: Optional[StatusType] = None
    sprint: Optional[str] = Field(default=None, max_length=100)
    priority: Optional[PriorityType] = None
    tag: Optional[str] = Field(default=None, max_length=60)
    assignees: Optional[List[AssigneeInput]] = None


class BulkResult(BaseModel):
    applied_ids: List[str]
    count: int


def _require_exactly_one_op(payload: BulkPayload) -> str:
    """Return payload.op after enforcing exactly-one-op value semantics (422)."""
    provided = {
        name
        for name, value in (
            ("status", payload.status),
            ("sprint", payload.sprint),
            ("priority", payload.priority),
            ("tag", payload.tag),
            ("assignees", payload.assignees),
        )
        if value is not None
    }
    required = _OP_VALUE_FIELD[payload.op]
    if required not in provided:
        raise HTTPException(
            status_code=422, detail=f"op '{payload.op}' requires '{required}'"
        )
    extras = sorted(provided - {required})
    if extras:
        raise HTTPException(
            status_code=422,
            detail=(
                f"only one op per request: unexpected {extras} for op '{payload.op}'"
            ),
        )
    return required


@router.post("/tasks/bulk", response_model=BulkResult)
def bulk_update(
    payload: BulkPayload,
    user: Dict[str, Any] = Depends(auth.require_permissions("tasks.edit")),
) -> Dict[str, Any]:
    if not payload.task_ids:
        raise HTTPException(status_code=400, detail="task_ids must not be empty")
    # Dedupe (order-preserving) so applied_ids/count stay truthful.
    task_ids: List[str] = list(dict.fromkeys(payload.task_ids))
    _require_exactly_one_op(payload)

    if payload.op == "move_sprint" and not (payload.sprint or "").strip():
        raise HTTPException(status_code=400, detail="Task sprint must not be blank")

    with db.get_conn() as conn:
        placeholders = ",".join("?" for _ in task_ids)
        rows = conn.execute(
            f"SELECT id, status, priority, sprint FROM tasks WHERE id IN ({placeholders})",
            task_ids,
        ).fetchall()
        found = {str(r["id"]): r for r in rows}
        missing = [tid for tid in task_ids if tid not in found]
        if missing:
            # 404 BEFORE any write — nothing is applied (atomicity).
            raise HTTPException(
                status_code=404,
                detail=f"Tasks not found: {', '.join(missing)}",
            )

        # Validate op values up front (still before any write), then apply.
        entries: List[Dict[str, Any]] = []
        if payload.op == "set_status":
            assert payload.status is not None  # guaranteed by _require_exactly_one_op
            for tid in task_ids:
                conn.execute(
                    "UPDATE tasks SET status = ?, updated_at = datetime('now') WHERE id = ?",
                    (payload.status, tid),
                )
                entries.append(
                    {
                        "task_id": tid,
                        "actor": user,
                        "action": db.ACTIVITY_ACTION_UPDATED,
                        "field": "status",
                        "old_value": found[tid]["status"],
                        "new_value": payload.status,
                    }
                )
        elif payload.op == "move_sprint":
            sprint = (payload.sprint or "").strip()
            # D-M2 parity with PUT /tasks: closed targets are rejected
            # before any write (move-OUT of closed stays allowed).
            db.require_target_sprint_open(conn, sprint)
            for tid in task_ids:
                conn.execute(
                    "UPDATE tasks SET sprint = ?, updated_at = datetime('now') WHERE id = ?",
                    (sprint, tid),
                )
                entries.append(
                    {
                        "task_id": tid,
                        "actor": user,
                        "action": db.ACTIVITY_ACTION_UPDATED,
                        "field": "sprint",
                        "old_value": found[tid]["sprint"],
                        "new_value": sprint,
                    }
                )
        elif payload.op == "set_priority":
            assert payload.priority is not None
            for tid in task_ids:
                conn.execute(
                    "UPDATE tasks SET priority = ?, updated_at = datetime('now') WHERE id = ?",
                    (payload.priority, tid),
                )
                entries.append(
                    {
                        "task_id": tid,
                        "actor": user,
                        "action": db.ACTIVITY_ACTION_UPDATED,
                        "field": "priority",
                        "old_value": found[tid]["priority"],
                        "new_value": payload.priority,
                    }
                )
        elif payload.op == "add_tag":
            assert payload.tag is not None
            canonical = db.validate_tags(conn, [payload.tag])  # 400 when unknown
            for tid in task_ids:
                current = db.tags_for_task(conn, tid)
                merged = current + [c for c in canonical if c not in current]
                db.set_task_tags(conn, tid, merged)
                entries.append(
                    {
                        "task_id": tid,
                        "actor": user,
                        "action": db.ACTIVITY_ACTION_UPDATED,
                        "field": "tags",
                        "old_value": json.dumps(sorted(current)),
                        "new_value": json.dumps(sorted(merged)),
                    }
                )
        else:  # set_assignees
            assert payload.assignees is not None
            normalized = db.validate_assignees(conn, payload.assignees)  # 400 when unknown
            new_names = json.dumps([f"{kind}:{ident}" for kind, ident in normalized])
            for tid in task_ids:
                db.set_task_assignees(conn, tid, normalized)
                entries.append(
                    {
                        "task_id": tid,
                        "actor": user,
                        "action": db.ACTIVITY_ACTION_UPDATED,
                        "field": "assignees",
                        "old_value": None,
                        "new_value": new_names,
                    }
                )
    # One trail entry per task, after commit (guarded; never breaks the op).
    db.log_activity_many(entries)
    return {"applied_ids": task_ids, "count": len(task_ids)}
