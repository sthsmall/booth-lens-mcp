"""ASGI middleware for client context and MCP API-key authentication."""

from __future__ import annotations

import hashlib
import threading
import time
from contextvars import ContextVar

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

client_ip: ContextVar[str] = ContextVar("booth_lens_mcp_client_ip", default="")
client_country: ContextVar[str] = ContextVar("booth_lens_mcp_client_country", default="")
authorization: ContextVar[str] = ContextVar("booth_lens_mcp_authorization", default="")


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


def _bearer(headers: Headers) -> str:
    raw = headers.get("authorization", "")
    if raw.lower().startswith("bearer "):
        return raw[7:].strip()
    return headers.get("x-api-key", "").strip()


class ClientContextMiddleware:
    """Expose the caller's IP, country, and Authorization header to tools."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        ip_token = client_ip.set(request_ip(scope))
        country_token = client_country.set(
            (headers.get("cf-ipcountry") or "")[:8]
        )
        auth_token = authorization.set(_bearer(headers))
        try:
            await self.app(scope, receive, send)
        finally:
            authorization.reset(auth_token)
            client_country.reset(country_token)
            client_ip.reset(ip_token)


class MCPAuthMiddleware:
    """Require a BOOTH Lens API key for every MCP request.

    The key is validated once against the backend and cached for a short time.
    The same Authorization header is forwarded to the backend by the tools,
    which enforces the account-level quota.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        validate_key,
        cache_ttl: float = 60.0,
    ) -> None:
        self.app = app
        self.validate_key = validate_key
        self.cache_ttl = max(1.0, cache_ttl)
        self._cache: dict[str, float] = {}
        self._lock = threading.Lock()

    def _cached(self, token_hash: str) -> bool:
        now = time.monotonic()
        with self._lock:
            expires = self._cache.get(token_hash)
            if expires is None:
                return False
            if expires <= now:
                self._cache.pop(token_hash, None)
                return False
            return True

    def _remember(self, token_hash: str) -> None:
        with self._lock:
            if len(self._cache) > 5000:
                now = time.monotonic()
                self._cache = {
                    key: expiry
                    for key, expiry in self._cache.items()
                    if expiry > now
                }
            self._cache[token_hash] = time.monotonic() + self.cache_ttl

    async def _auth_error(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        *,
        code: str,
        message: str,
        status: int = 401,
    ) -> None:
        headers = {"Cache-Control": "no-store"}
        if status == 401:
            headers["WWW-Authenticate"] = 'Bearer realm="booth-lens"'
        response = JSONResponse(
            {"error": code, "message": message},
            status_code=status,
            headers=headers,
        )
        await response(scope, receive, send)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        if scope.get("method") == "OPTIONS":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        token = _bearer(headers)
        if not token:
            await self._auth_error(
                scope,
                receive,
                send,
                code="missing_api_key",
                message=(
                    "BOOTH Lens MCP requires an API key. Create one at "
                    "https://booth.catlee.fun/ and send "
                    "Authorization: Bearer bl_live_..."
                ),
            )
            return

        if not token.startswith("bl_live_") or len(token) > 200:
            await self._auth_error(
                scope,
                receive,
                send,
                code="invalid_api_key",
                message="API key format is invalid.",
            )
            return

        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        if not self._cached(token_hash):
            try:
                await self.validate_key(token)
            except Exception as exc:  # noqa: BLE001
                status = getattr(exc, "status", None)
                if status in (401, 403):
                    await self._auth_error(
                        scope,
                        receive,
                        send,
                        code="invalid_api_key",
                        message="API key is invalid or revoked.",
                    )
                else:
                    await self._auth_error(
                        scope,
                        receive,
                        send,
                        code="auth_unavailable",
                        message="Could not validate the API key; try again shortly.",
                        status=503,
                    )
                return
            self._remember(token_hash)

        await self.app(scope, receive, send)
