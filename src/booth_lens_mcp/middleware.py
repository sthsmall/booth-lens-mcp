"""ASGI middleware for client IP forwarding and MCP request throttling."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from contextvars import ContextVar
from typing import Deque

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

client_ip: ContextVar[str] = ContextVar("booth_lens_mcp_client_ip", default="")
client_country: ContextVar[str] = ContextVar("booth_lens_mcp_client_country", default="")


def request_ip(scope: Scope) -> str:
    headers = Headers(scope=scope)
    forwarded = (headers.get("x-forwarded-for") or "").split(",")[0].strip()
    client = scope.get("client") or ("", 0)
    return (
        headers.get("cf-connecting-ip")
        or forwarded
        or headers.get("x-real-ip")
        or client[0]
        or "unknown"
    )


class _RateLimiter:
    def __init__(self, limit_per_minute: int) -> None:
        self.limit = limit_per_minute
        self._buckets: dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        if self.limit <= 0:
            return True
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            bucket = self._buckets[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.limit:
                return False
            bucket.append(now)
            if len(self._buckets) > 20000 and len(bucket) == 1:
                # Keep a runaway number of client buckets from growing forever.
                stale = [k for k, q in self._buckets.items() if not q or q[-1] <= cutoff]
                for k in stale[:5000]:
                    self._buckets.pop(k, None)
            return True


class MCPGuardMiddleware:
    """Attach the real client IP to the request and rate-limit MCP traffic."""

    def __init__(self, app: ASGIApp, *, limit_per_minute: int) -> None:
        self.app = app
        self.limiter = _RateLimiter(limit_per_minute)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        ip = request_ip(scope)
        if not self.limiter.allow(ip):
            response = JSONResponse(
                {"error": "Too many MCP requests; please retry shortly."},
                status_code=429,
                headers={"Retry-After": "60", "Cache-Control": "no-store"},
            )
            await response(scope, receive, send)
            return

        ip_token = client_ip.set(ip)
        country_token = client_country.set((headers.get("cf-ipcountry") or "")[:8])
        try:
            await self.app(scope, receive, send)
        finally:
            client_country.reset(country_token)
            client_ip.reset(ip_token)
