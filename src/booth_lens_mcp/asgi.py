"""Standalone Streamable HTTP app for self-hosting the adapter."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import __version__
from .config import Settings
from .server import create_mcp

settings = Settings.from_env()
mcp, mcp_app = create_mcp(settings)


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="BOOTH Lens MCP", version=__version__, lifespan=lifespan)
app.mount("/mcp", mcp_app)


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True, "service": "booth-lens-mcp", "version": __version__}


def main() -> None:
    import uvicorn

    uvicorn.run(
        "booth_lens_mcp.asgi:app",
        host=settings.listen_host,
        port=settings.listen_port,
    )
