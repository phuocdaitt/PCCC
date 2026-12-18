"""Realtime change notifications over Server-Sent Events (SSE).

Every successful write request (POST/PUT/PATCH/DELETE) on a data resource is
appended to the ``realtime_events`` table. Each SSE connection polls that
table for rows newer than the last id it delivered and forwards them to the
browser, which then re-fetches the affected resource through the normal
authorised REST endpoints (events never carry business data).

Using PostgreSQL as the event log keeps realtime working when the backend runs
as several serverless instances (Vercel): an event written by one instance is
seen by streams served from any other instance. Streams are closed after
``STREAM_MAX_SECONDS`` and the client reconnects with ``?since=<last id>``, so
no event is lost across reconnects.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from typing import Optional

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select, text

from app.auth import compute_password_fingerprint, decode_access_token
from app.db import AsyncSessionLocal, engine
from app.db_models import User

logger = logging.getLogger("pccc.realtime")

POLL_SECONDS = float(os.environ.get("PCCC_REALTIME_POLL_SECONDS", "2"))
HEARTBEAT_SECONDS = 20
_SERVERLESS = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
STREAM_MAX_SECONDS = int(os.environ.get("PCCC_REALTIME_MAX_SECONDS", "240" if _SERVERLESS else "1800"))
RETENTION_HOURS = 24
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

_IGNORED_PATHS = (
    "/api/auth/login",
    "/api/auth/login-json",
    "/api/auth/refresh",
    "/api/auth/logout",
    "/api/report/",
    "/api/realtime",
)
_SESSION_ID_RE = re.compile(r"^/api/sessions/([^/]+)")

_table_ready = False
_table_lock = asyncio.Lock()
_last_cleanup = 0.0


async def ensure_table() -> None:
    global _table_ready
    if _table_ready:
        return
    async with _table_lock:
        if _table_ready:
            return
        async with engine.begin() as conn:
            if conn.dialect.name == "postgresql":
                await conn.execute(text(
                    "CREATE TABLE IF NOT EXISTS realtime_events ("
                    " id BIGSERIAL PRIMARY KEY,"
                    " topic VARCHAR(32) NOT NULL,"
                    " owner_id VARCHAR(32),"
                    " payload TEXT NOT NULL,"
                    " created_at TIMESTAMPTZ NOT NULL DEFAULT now())"
                ))
            else:  # SQLite (tests)
                await conn.execute(text(
                    "CREATE TABLE IF NOT EXISTS realtime_events ("
                    " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                    " topic VARCHAR(32) NOT NULL,"
                    " owner_id VARCHAR(32),"
                    " payload TEXT NOT NULL,"
                    " created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP)"
                ))
        _table_ready = True


def classify_write(method: str, path: str) -> Optional[dict]:
    """Map a write request to a realtime topic, or None when nothing should be published."""
    if method not in WRITE_METHODS or not path.startswith("/api/"):
        return None
    if any(path.startswith(p) for p in _IGNORED_PATHS):
        return None
    if path.startswith("/api/documents"):
        return {"topic": "documents"}
    if path.startswith(("/api/auth/users", "/api/auth/register", "/api/auth/me")):
        return {"topic": "users"}
    m = _SESSION_ID_RE.match(path)
    if m:
        return {"topic": "sessions", "sessionId": m.group(1), "action": "delete" if method == "DELETE" else "update"}
    if path.startswith("/api/sessions"):
        return {"topic": "sessions", "action": "create"}
    if path.startswith(("/api/chat", "/api/ocr")):
        return {"topic": "sessions", "action": "update"}
    return None


async def publish(event: dict, *, owner_id: Optional[str] = None) -> None:
    """Append an event. Session events are delivered to their owner and admins only."""
    global _last_cleanup
    await ensure_table()
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO realtime_events (topic, owner_id, payload) VALUES (:t, :o, :p)"),
            {"t": event["topic"], "o": owner_id, "p": json.dumps(event, ensure_ascii=False)},
        )
        now = time.time()
        if now - _last_cleanup > 600 and conn.dialect.name == "postgresql":
            _last_cleanup = now
            await conn.execute(text(
                f"DELETE FROM realtime_events WHERE created_at < now() - interval '{RETENTION_HOURS} hours'"
            ))


async def realtime_publish_middleware(request: Request, call_next):
    response = await call_next(request)
    try:
        if response.status_code < 400:
            event = classify_write(request.method, request.url.path)
            if event:
                actor_id: Optional[str] = None
                auth = request.headers.get("authorization", "")
                if auth.lower().startswith("bearer "):
                    try:
                        actor_id = decode_access_token(auth[7:].strip(), allow_grace_seconds=300).get("sub")
                    except HTTPException:
                        actor_id = None
                event.update({
                    "actorId": actor_id,
                    "clientId": request.headers.get("x-client-id", "")[:64],
                    "ts": int(time.time() * 1000),
                })
                await publish(event, owner_id=actor_id if event["topic"] == "sessions" else None)
    except Exception:  # noqa: BLE001 - realtime must never break the API response
        logger.exception("Realtime publish failed")
    return response


router = APIRouter(prefix="/api/realtime", tags=["realtime"])


async def _authenticate(request: Request) -> tuple[User, int]:
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else request.query_params.get("access_token", "")
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Chưa đăng nhập.")
    payload = decode_access_token(token)
    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User).where(User.id == payload.get("sub")))).scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Tài khoản không tồn tại hoặc đã bị khoá.")
    if payload.get("pwd") != compute_password_fingerprint(user.hashed_password, user.role):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Phiên đăng nhập đã bị thu hồi.")
    return user, int(payload.get("exp", 0))


async def _fetch_since(last_id: int, user: User) -> list[tuple[int, str]]:
    async with engine.connect() as conn:
        rows = (await conn.execute(
            text(
                "SELECT id, payload FROM realtime_events WHERE id > :last"
                " AND (owner_id IS NULL OR owner_id = :uid OR :is_admin)"
                " ORDER BY id LIMIT 100"
            ),
            {"last": last_id, "uid": user.id, "is_admin": user.role == "admin"},
        )).all()
    return [(int(r[0]), r[1]) for r in rows]


async def _max_id() -> int:
    async with engine.connect() as conn:
        return int((await conn.execute(text("SELECT COALESCE(MAX(id), 0) FROM realtime_events"))).scalar() or 0)


@router.get("/stream")
async def stream(request: Request) -> StreamingResponse:
    user, exp = await _authenticate(request)
    await ensure_table()
    raw_since = request.query_params.get("since") or request.headers.get("last-event-id") or ""
    last_id = int(raw_since) if raw_since.isdigit() else await _max_id()

    async def gen():
        nonlocal last_id
        started = time.monotonic()
        last_beat = started
        yield "retry: 2000\n\n"
        yield f"id: {last_id}\nevent: ready\ndata: {json.dumps({'userId': user.id, 'lastId': last_id})}\n\n"
        while True:
            if await request.is_disconnected():
                break
            now = time.monotonic()
            if now - started > STREAM_MAX_SECONDS or (exp and time.time() >= exp):
                yield "event: reconnect\ndata: {}\n\n"
                break
            try:
                rows = await _fetch_since(last_id, user)
            except Exception:  # noqa: BLE001
                logger.exception("Realtime poll failed")
                rows = []
            for row_id, payload in rows:
                last_id = row_id
                yield f"id: {row_id}\nevent: change\ndata: {payload}\n\n"
            if rows:
                last_beat = now
            elif now - last_beat > HEARTBEAT_SECONDS:
                last_beat = now
                yield ": ping\n\n"
            await asyncio.sleep(POLL_SECONDS)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
