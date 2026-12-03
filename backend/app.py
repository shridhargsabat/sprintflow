"""FastAPI backend for SprintFlow with SQLite persistence."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import AsyncIterator, List

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

import db
import burndown
import bulk
import epics
import githubint
import recurring
import tasktemplates
import timetracking
from routers import auth as auth_router
from routers import board, demo, settings, sprints, tags, tasks, team, users
from routers import assist
from routers import notifications
from routers.board import MAX_IMPORT_BODY_BYTES


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    db.init_db()
    yield


app = FastAPI(
    title="SprintFlow API",
    version="1.0.0",
    description="Sprint management backend with Dashboard KPIs, Kanban board, Backlog, and SQLite storage.",
    lifespan=lifespan,
)


class ImportBodyLimitMiddleware:
    """HG-05: enforce the import byte cap BEFORE Pydantic parses the body.

    Raw ASGI (not BaseHTTPMiddleware — that would buffer the body itself):
    on POST /api/import, reject over-cap Content-Length with 413 without
    reading a byte, and reject length-less/chunked bodies outright (a chunked
    request reports no length, so the old in-endpoint check treated it as 0
    and a ~100MB body could reach the parser). nginx's client_max_body_size
    is the outer layer; the in-endpoint check in board.py stays as
    defense-in-depth.
    """

    def __init__(self, app) -> None:  # type: ignore[no-untyped-def]
        self.app = app

    async def __call__(self, scope, receive, send) -> None:  # type: ignore[no-untyped-def]
        if (
            scope.get("type") == "http"
            and scope.get("method") == "POST"
            and scope.get("path") == "/api/import"
        ):
            length: int | None = None
            length_present = False
            for raw_name, raw_value in scope.get("headers", []):
                if raw_name == b"content-length":
                    length_present = True
                    try:
                        length = int(raw_value.decode("latin-1"))
                    except ValueError:
                        length = None
                    break
            if not length_present or length is None:
                await JSONResponse(
                    status_code=413,
                    content={
                        "detail": "Import requires a Content-Length header "
                        "(chunked/length-less bodies are not accepted)"
                    },
                )(scope, receive, send)
                return
            if length > MAX_IMPORT_BODY_BYTES:
                await JSONResponse(
                    status_code=413,
                    content={
                        "detail": f"Import body too large: {length} bytes "
                        f"(max {MAX_IMPORT_BODY_BYTES})"
                    },
                )(scope, receive, send)
                return
        await self.app(scope, receive, send)


# Added first = runs innermost, so CORS still wraps the 413 responses.
app.add_middleware(ImportBodyLimitMiddleware)


def _cors_allow_origins() -> List[str]:
    """HG-21: explicit CORS allow-list (was allow_origins=['*'] + credentials,
    which made Starlette echo back ANY Origin as trusted).

    Override with SPRINTFLOW_CORS_ORIGINS="https://a,https://b". The default
    covers the two known hosts (team prod + public demo) plus local Vite
    dev; same-origin traffic via the nginx /api/ proxy needs no CORS entry.
    """
    raw = os.environ.get("SPRINTFLOW_CORS_ORIGINS")
    if raw is not None and raw.strip():
        return [o.strip() for o in raw.split(",") if o.strip()]
    return [
        "https://sprintflow.ai-automation-hub.tech",
        "https://demo-sprintflow.ai-automation-hub.tech",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]


app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_allow_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# HG-02: trust X-Forwarded-For so the login throttle keys on the real
# client IP instead of the nginx container IP. Safe: the backend is only
# reachable through nginx on the isolated compose network (no published
# backend port), and gunicorn runs with --forwarded-allow-ips='*'.
app.add_middleware(ProxyHeadersMiddleware, trusted_hosts="*")

app.include_router(auth_router.router)
app.include_router(tasks.router)
app.include_router(team.router)
app.include_router(users.router)
app.include_router(board.router)
app.include_router(demo.router)
app.include_router(settings.router)
app.include_router(sprints.router)
app.include_router(tags.router)
app.include_router(notifications.router)
app.include_router(burndown.router)
app.include_router(recurring.router)
app.include_router(timetracking.router)
app.include_router(githubint.router)
app.include_router(bulk.router)
app.include_router(tasktemplates.router)
app.include_router(epics.router)
app.include_router(assist.router)
