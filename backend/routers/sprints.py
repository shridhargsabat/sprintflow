"""Sprint configuration + lifecycle endpoints for SprintFlow API."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException

import auth
import db
from models import SprintClosePayload, SprintCreate, SprintRolloverPayload, SprintUpdate

router = APIRouter(prefix="/api")


@router.get("/sprints")
def get_sprints(
    _user: Dict[str, Any] = Depends(auth.get_current_user),
) -> List[Dict[str, Any]]:
    return db.list_sprints()


@router.get("/sprints/velocity")
def get_sprint_velocity(
    _user: Dict[str, Any] = Depends(auth.get_current_user),
) -> List[Dict[str, Any]]:
    return db.list_sprint_velocity()


@router.get("/sprints/{sprint_id}/report")
def get_sprint_report(
    sprint_id: str,
    _user: Dict[str, Any] = Depends(auth.get_current_user),
) -> Dict[str, Any]:
    report = db.get_sprint_report(sprint_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Sprint not found")
    return report


@router.post("/sprints", status_code=201)
def create_sprint(
    payload: SprintCreate,
    _user: Dict[str, Any] = Depends(auth.require_permissions("sprints.manage")),
) -> Dict[str, Any]:
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="Sprint name must not be blank")
    return db.create_sprint(payload.name, payload.startDate, payload.lengthDays)


@router.put("/sprints/{sprint_id}")
def update_sprint(
    sprint_id: str,
    payload: SprintUpdate,
    _user: Dict[str, Any] = Depends(auth.require_permissions("sprints.manage")),
) -> Dict[str, Any]:
    if payload.name is not None:
        # No UNIQUE constraint on sprints.name (see DDL), so guard here:
        # reject names colliding with another sprint's id or name (case-insensitive),
        # otherwise id-or-name lookups (board filter, burndown) go ambiguous.
        lowered = payload.name.lower()
        # HG-09: non-converging raw select — list_sprints() would persist
        # date-true closes of unrelated sprints as a rename side effect.
        for other in db.list_sprint_id_names():
            if other["id"] == sprint_id:
                continue
            if other["id"].lower() == lowered or other["name"].lower() == lowered:
                raise HTTPException(status_code=409, detail=f"Sprint already exists: {payload.name}")
    updated = db.update_sprint(
        sprint_id,
        start_date=payload.startDate,
        length_days=payload.lengthDays,
        name=payload.name,
        goal=payload.goal,
        goal_provided="goal" in payload.model_fields_set,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Sprint not found")
    return updated


@router.post("/sprints/{sprint_id}/activate")
def activate_sprint(
    sprint_id: str,
    _user: Dict[str, Any] = Depends(auth.require_permissions("sprints.manage")),
) -> Dict[str, Any]:
    updated = db.activate_sprint(sprint_id)
    if updated is None:
        raise HTTPException(status_code=404, detail="Sprint not found")
    return updated


@router.post("/sprints/{sprint_id}/close")
def close_sprint(
    sprint_id: str,
    payload: Optional[SprintClosePayload] = None,
    user: Dict[str, Any] = Depends(auth.require_permissions("sprints.manage")),
) -> Dict[str, Any]:
    result = db.close_sprint(
        sprint_id, rollover_to=payload.rolloverTo if payload else None, actor=user
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Sprint not found")
    return result


@router.post("/sprints/{sprint_id}/rollover")
def rollover_sprint(
    sprint_id: str,
    payload: SprintRolloverPayload,
    user: Dict[str, Any] = Depends(auth.require_permissions("sprints.manage")),
) -> Dict[str, Any]:
    result = db.rollover_sprint(sprint_id, payload.target_sprint, actor=user)
    if result is None:
        raise HTTPException(status_code=404, detail="Sprint not found")
    return result
