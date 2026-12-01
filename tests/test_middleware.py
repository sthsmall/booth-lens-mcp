"""Tests for MCP API-key middleware."""

from __future__ import annotations

import asyncio

import httpx
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from booth_lens_mcp.middleware import MCPAuthMiddleware


async def _ok(request):
    return JSONResponse({"ok": True})


async def _run(app, headers):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post("/mcp/", headers=headers, json={})


def test_missing_api_key_is_rejected():
    app = Starlette(routes=[Route("/mcp/", _ok, methods=["POST"])])
    calls = {"n": 0}

    async def validate(token):
        calls["n"] += 1

    guarded = MCPAuthMiddleware(app, validate_key=validate)
    response = asyncio.run(_run(guarded, {}))
    assert response.status_code == 401
    assert response.json()["error"] == "missing_api_key"
    assert calls["n"] == 0


def test_invalid_api_key_is_rejected():
    app = Starlette(routes=[Route("/mcp/", _ok, methods=["POST"])])

    async def validate(token):
        raise PermissionError("bad key")

    class Error(Exception):
        status = 401

    async def validate_with_status(token):
        raise Error()

    guarded = MCPAuthMiddleware(app, validate_key=validate_with_status)
    response = asyncio.run(
        _run(guarded, {"Authorization": "Bearer bl_live_bad"})
    )
    assert response.status_code == 401
    assert response.json()["error"] == "invalid_api_key"


def test_valid_api_key_is_cached():
    app = Starlette(routes=[Route("/mcp/", _ok, methods=["POST"])])
    calls = {"n": 0}

    async def validate(token):
        calls["n"] += 1
        assert token == "bl_live_good"

    guarded = MCPAuthMiddleware(app, validate_key=validate)
    headers = {"Authorization": "Bearer bl_live_good"}
    first = asyncio.run(_run(guarded, headers))
    second = asyncio.run(_run(guarded, headers))
    assert first.status_code == 200
    assert second.status_code == 200
    assert calls["n"] == 1
