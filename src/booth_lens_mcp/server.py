"""BOOTH Lens remote MCP server."""

from __future__ import annotations

import logging
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field
from starlette.types import ASGIApp

from . import __version__
from .api import (
    BoothLensAPIError,
    BoothLensClient,
    decode_image_base64,
)
from .config import Settings
from .middleware import (
    ClientContextMiddleware,
    MCPAuthMiddleware,
    authorization,
    client_country,
    client_ip,
)

logger = logging.getLogger("booth-lens-mcp")

Pool = Literal["clothing", "hair"]

INSTRUCTIONS = """BOOTH Lens searches the BOOTH catalog of VRM outfits and hair by image or text.

Use:
- search_by_text for natural-language queries (Chinese, English, or Japanese).
- search_by_image for a base64 image or data URL supplied by the user.
- search_by_image_url for a public image URL the service can fetch.
- health to check which pools are currently available.

Results contain BOOTH item IDs, names, item URLs, image URLs, hearts, and similarity scores.
Always show the BOOTH item URL when recommending an item. Uploaded query images are stored by the service by default.
An API key is required. Search quota is per account and shared across API keys and MCP.
BOOTH Lens is sponsor-supported: https://booth.catlee.fun/sponsors
"""


def _forward_headers() -> dict[str, str]:
    headers: dict[str, str] = {}
    ip = client_ip.get()
    if ip:
        headers["CF-Connecting-IP"] = ip
    country = client_country.get()
    if country:
        headers["CF-IPCountry"] = country
    token = authorization.get()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _error(exc: Exception) -> dict[str, Any]:
    if isinstance(exc, BoothLensAPIError):
        return {
            "ok": False,
            "error": str(exc),
            "status": exc.status,
            "retry_after": exc.retry_after,
        }
    logger.exception("MCP tool failed")
    return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def create_mcp(settings: Settings | None = None) -> tuple[MCPServer, ASGIApp]:
    """Build the MCP server and its guarded Streamable HTTP ASGI app."""

    settings = settings or Settings.from_env()
    client = BoothLensClient(
        settings.api_base_url,
        timeout=settings.request_timeout,
        user_agent=settings.user_agent,
    )
    mcp = MCPServer(
        name="BOOTH Lens",
        version=__version__,
        instructions=INSTRUCTIONS,
    )

    @mcp.tool(
        description=(
            "Search BOOTH Lens by natural language. Use this when the user describes "
            "an outfit, clothing item, or hairstyle in words (Chinese, English, or Japanese). "
            "Returns visually/textually matching BOOTH items with public URLs."
        )
    )
    async def search_by_text(
        query: Annotated[
            str,
            Field(description="Search description, up to 200 characters."),
        ],
        pool: Annotated[
            Pool,
            Field(description="Catalog pool: clothing or hair."),
        ] = "clothing",
        top_k: Annotated[
            int,
            Field(description="Number of results to return (1-50)."),
        ] = 12,
    ) -> dict[str, Any]:
        try:
            text = query.strip()
            if not text:
                return {"ok": False, "error": "query must not be empty"}
            if len(text) > 200:
                return {"ok": False, "error": "query must be 200 characters or fewer"}
            limit = max(1, min(int(top_k), 50))
            return await client.search_text(
                text,
                pool=pool,
                top_k=limit,
                headers=_forward_headers(),
            )
        except Exception as exc:  # noqa: BLE001
            return _error(exc)

    @mcp.tool(
        description=(
            "Search BOOTH Lens by a query image supplied as base64 or a data: URL. "
            "Use this for visual similarity when the user provides image bytes. "
            "The image is sent to the service and stored by default."
        )
    )
    async def search_by_image(
        image_base64: Annotated[
            str,
            Field(
                description=(
                    "Raw base64 or a data:image/...;base64,... URL. "
                    "Images up to 20 MB are accepted."
                )
            ),
        ],
        pool: Annotated[
            Pool,
            Field(description="Catalog pool: clothing or hair."),
        ] = "clothing",
        top_k: Annotated[
            int,
            Field(description="Number of results to return (1-50)."),
        ] = 12,
    ) -> dict[str, Any]:
        try:
            image, mime_type = decode_image_base64(
                image_base64,
                max_bytes=settings.max_image_bytes,
            )
            limit = max(1, min(int(top_k), 50))
            return await client.search_image(
                image,
                mime_type=mime_type,
                pool=pool,
                top_k=limit,
                headers=_forward_headers(),
            )
        except Exception as exc:  # noqa: BLE001
            return _error(exc)

    @mcp.tool(
        description=(
            "Search BOOTH Lens by a public image URL. Use this when the user provides "
            "an https image link that the service can fetch directly. "
            "The service fetches the image and stores it by default."
        )
    )
    async def search_by_image_url(
        image_url: Annotated[
            str,
            Field(description="Public http(s) URL of the query image."),
        ],
        pool: Annotated[
            Pool,
            Field(description="Catalog pool: clothing or hair."),
        ] = "clothing",
        top_k: Annotated[
            int,
            Field(description="Number of results to return (1-50)."),
        ] = 12,
    ) -> dict[str, Any]:
        try:
            url = image_url.strip()
            parsed = urlsplit(url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                return {"ok": False, "error": "image_url must be a public http(s) URL"}
            if len(url) > 2048:
                return {"ok": False, "error": "image_url must be 2048 characters or fewer"}
            limit = max(1, min(int(top_k), 50))
            return await client.search_image_url(
                url,
                pool=pool,
                top_k=limit,
                headers=_forward_headers(),
            )
        except Exception as exc:  # noqa: BLE001
            return _error(exc)

    @mcp.tool(
        description=(
            "Check BOOTH Lens service health and which search pools are loaded. "
            "Use this if a search fails or to discover whether hair search is available."
        )
    )
    async def health() -> dict[str, Any]:
        try:
            return await client.health()
        except Exception as exc:  # noqa: BLE001
            return _error(exc)

    mcp_app = mcp.streamable_http_app(
        streamable_http_path="/",
        stateless_http=True,
        max_request_body_size=max(
            settings.max_body_bytes,
            settings.max_image_bytes + 2 * 1024 * 1024,
        ),
        session_idle_timeout=300,
        max_sessions=1000,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=list(settings.allowed_hosts),
            allowed_origins=list(settings.allowed_origins),
        ),
        host=settings.public_host or "localhost",
    )
    guarded = ClientContextMiddleware(
        MCPAuthMiddleware(mcp_app, validate_key=client.key_me)
    )
    return mcp, guarded
