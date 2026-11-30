"""FastAPI backend for SprintFlow with SQLite persistence."""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

import db
from routers import auth as auth_router
from routers import board, demo, settings, sprints, tags, tasks, team, users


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

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "*"],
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
