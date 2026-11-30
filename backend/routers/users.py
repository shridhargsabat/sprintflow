"""Login-user directory for task assignment. Requires team.view (HG-15)."""
from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends

import auth
import db

router = APIRouter(prefix="/api")


@router.get("/users/directory")
def user_directory(
    _user: Dict[str, Any] = Depends(auth.require_permissions("team.view")),
) -> List[Dict[str, Any]]:
    """Login-user roster [{id, name, email}] for assignment pickers.

    HG-15: previously any authenticated user got the full email roster
    here while GET /team 403s viewers. The roster now requires team.view
    like /team; viewers' pickers fail soft to member-only (TaskModal
    dirFailed, FilterBar catch), so no viewer flow breaks.
    """
    return db.list_user_directory()
