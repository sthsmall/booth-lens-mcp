"""Environment-driven configuration for the BOOTH Lens MCP server."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _csv(name: str) -> list[str]:
    return [part.strip() for part in os.getenv(name, "").split(",") if part.strip()]


@dataclass(frozen=True)
class Settings:
    """Runtime settings.

    The defaults target the hosted BOOTH Lens service. Set
    BOOTH_LENS_API_URL to point at a self-hosted backend.
    """

    api_base_url: str = "https://booth.catlee.fun"
    public_host: str = "localhost"
    allowed_hosts: tuple[str, ...] = ()
    allowed_origins: tuple[str, ...] = ()
    rate_limit_per_minute: int = 120
    max_body_bytes: int = 32 * 1024 * 1024
    max_image_bytes: int = 20 * 1024 * 1024
    request_timeout: float = 120.0
    listen_host: str = "127.0.0.1"
    listen_port: int = 8002
    user_agent: str = "booth-lens-mcp/0.1.0"

    @classmethod
    def from_env(cls) -> "Settings":
        public_host = os.getenv("BOOTH_MCP_PUBLIC_HOST", "localhost").strip()
        hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
        origins = ["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"]
        if public_host and public_host not in {"127.0.0.1", "localhost", "::1"}:
            bare_host = public_host.removeprefix("http://").removeprefix("https://").strip("/")
            if bare_host:
                hosts.extend([bare_host, f"{bare_host}:*"])
                origins.extend(
                    [
                        f"https://{bare_host}",
                        f"https://{bare_host}:*",
                        f"http://{bare_host}",
                        f"http://{bare_host}:*",
                    ]
                )
        hosts.extend(_csv("BOOTH_MCP_ALLOWED_HOSTS"))
        origins.extend(_csv("BOOTH_MCP_ALLOWED_ORIGINS"))
        return cls(
            api_base_url=os.getenv("BOOTH_LENS_API_URL", "https://booth.catlee.fun").rstrip("/"),
            public_host=public_host,
            allowed_hosts=tuple(dict.fromkeys(hosts)),
            allowed_origins=tuple(dict.fromkeys(origins)),
            rate_limit_per_minute=max(0, _int("BOOTH_MCP_RATE_LIMIT", 120)),
            max_body_bytes=max(1024 * 1024, _int("BOOTH_MCP_MAX_BODY_BYTES", 32 * 1024 * 1024)),
            max_image_bytes=max(1, _int("BOOTH_MCP_MAX_IMAGE_BYTES", 20 * 1024 * 1024)),
            request_timeout=max(5.0, _float("BOOTH_MCP_REQUEST_TIMEOUT", 120.0)),
            listen_host=os.getenv("BOOTH_MCP_HOST", "127.0.0.1"),
            listen_port=max(1, _int("BOOTH_MCP_PORT", 8002)),
            user_agent=os.getenv("BOOTH_MCP_USER_AGENT", "booth-lens-mcp/0.1.0"),
        )
