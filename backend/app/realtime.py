"""Realtime change notifications over Server-Sent Events (SSE).

Every successful write request (POST/PUT/PATCH/DELETE) on a data resource is
published to all connected browsers as a small JSON event. The browser then
re-fetches the affected resource through the normal authorised REST endpoints,
so the event itself never carries business data.

The bus is in-process, which matches the single-worker uvicorn deployment
(see entrypoint.sh). Scaling to several workers would require swapping the bus
for PostgreSQL LISTEN/NOTIFY or Redis pub/sub.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Optional, Set

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.auth import compute_password_fingerprint, decode_access_token
from app.db import AsyncSessionLocal
from app.db_models import User

logger = logging.getLogger("pccc.realtime")

HEARTBEAT_SECONDS = 20
MAX_QUEUE = 100
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# Read-only POST endpoints that do not change stored data.
_IGNORED_PATHS = (
    "/api/auth/login",
    "/api/auth/login-json",
    "/api/auth/refresh",
    "/api/auth/logout",
    "/api/report/",
    "/api/realtime",
)

_SESSION_ID_RE = re.compile(r"^/api/sessions/([^/]+)")


class _Subscriber:
    __slots__ = ("queue", "user_id", "role")

    def __init__(self, user_id: str, role: str) -> None:
        self.queue: asyncio.Queue[str] = asyncio.Queue(maxsize=MAX_QUEUE)
        self.user_id = user_id
        self.role = role


class RealtimeBus:
    def __init__(self) -> None:
        self._subs: Set[_Subscriber] = set()

    def subscribe(self, user_id: str, role: str) -> _Subscriber:
        sub = _Subscriber(user_id, role)
        self._subs.add(sub)
        return sub

    def unsubscribe(self, sub: _Subscriber) -> None:
        self._subs.discard(sub)

    @property
    def client_count(self) -> int:
        return len(self._subs)

    def publish(self, event: dict, *, owner_id: Optional[str] = None) -> None:
        """Send event to every subscriber. Session events go to the owner and admins only."""
        payload = json.dumps(event, ensure_ascii=False)
        for sub in list(self._subs):
            if owner_id and sub.role != "admin" and sub.user_id != owner_id:
                continue
            try:
                sub.queue.put_nowait(payload)
            except asyncio.QueueFull:
                # Slow client: drop the oldest event and tell it to resync everything.
                try:
                    sub.queue.get_nowait()
                    sub.queue.put_nowait(json.dumps({"topic": "resync"}))
                except (asyncio.QueueEmpty, asyncio.QueueFull):
                    pass


bus = RealtimeBus()


def classify_write(method: str, path: str) -> Optional[dict]:
    """Map a write request to a realtime topic, or None when nothing should be published."""
    if method not in WRITE_METHODS or not path.startswith("/api/"):
        return None
    if any(path.startswith(p) for p in _IGNORED_PATHS):
        return None
    if path.startswith("/api/documents"):
        return {"topic": "documents"}
    if path.startswith("/api/auth/users") or path.startswith("/api/auth/register") or path.startswith("/api/auth/me"):
        return {"topic": "users"}
    m = _SESSION_ID_RE.match(path)
    if m:
        return {"topic": "sessions", "sessionId": m.group(1), "action": "delete" if method == "DELETE" else "update"}
    if path.startswith("/api/sessions"):
        return {"topic": "sessions", "action": "create"}
    if path.startswith("/api/chat") or path.startswith("/api/ocr"):
        return {"topic": "sessions", "action": "update"}
    return None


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
                event.update(
                    {
                        "actorId": actor_id,
                        "clientId": request.headers.get("x-client-id", "")[:64],
                        "ts": int(time.time() * 1000),
                    }
                )
                owner = actor_id if event["topic"] == "sessions" else None
                bus.publish(event, owner_id=owner)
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


@router.get("/stream")
async def stream(request: Request) -> StreamingResponse:
    user, exp = await _authenticate(request)
    sub = bus.subscribe(user.id, user.role)

    async def gen():
        try:
            yield "retry: 3000\n\n"
            yield f"event: ready\ndata: {json.dumps({'userId': user.id})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                # Close when the access token expires: the client reconnects with a refreshed token.
                if exp and time.time() >= exp:
                    yield "event: reauth\ndata: {}\n\n"
                    break
                try:
                    data = await asyncio.wait_for(sub.queue.get(), timeout=HEARTBEAT_SECONDS)
                    yield f"event: change\ndata: {data}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            bus.unsubscribe(sub)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


@router.get("/status")
async def realtime_status() -> dict:
    return {"clients": bus.client_count}
