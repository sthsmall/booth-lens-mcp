"""HTTP client for the BOOTH Lens public API."""

from __future__ import annotations

import base64
import binascii
import re
from typing import Any

import httpx


class BoothLensAPIError(RuntimeError):
    """An error returned by the BOOTH Lens API."""

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def decode_image_base64(value: str, *, max_bytes: int) -> tuple[bytes, str]:
    """Decode a raw base64 string or a data: URL.

    Returns (bytes, mime_type). Raises ValueError for malformed or oversized input.
    """

    if not isinstance(value, str) or not value.strip():
        raise ValueError("image_base64 must be a non-empty base64 string")

    raw = value.strip()
    mime_type = "image/jpeg"
    if raw.startswith("data:"):
        header, separator, payload = raw.partition(",")
        if not separator:
            raise ValueError("image_base64 data URL is missing the comma separator")
        metadata = header[5:].split(";")
        if metadata and metadata[0]:
            mime_type = metadata[0].strip().lower()
        raw = payload

    if not mime_type.startswith("image/"):
        raise ValueError("image_base64 must contain an image/* data URL")

    # Limit before decode as well as after; base64 is about 4/3 of the payload.
    max_encoded = int(max_bytes * 4 / 3) + 4096
    if len(raw) > max_encoded:
        raise ValueError(f"image is larger than the {max_bytes // (1024 * 1024)} MB limit")

    compact = re.sub(r"\s+", "", raw)
    compact += "=" * (-len(compact) % 4)
    try:
        data = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("image_base64 is not valid base64") from exc

    if not data:
        raise ValueError("image_base64 decoded to an empty payload")
    if len(data) > max_bytes:
        raise ValueError(f"image is larger than the {max_bytes // (1024 * 1024)} MB limit")
    return data, mime_type


def compact_result(data: dict[str, Any], top_k: int) -> dict[str, Any]:
    hits = data.get("hits") or []
    items: list[dict[str, Any]] = []
    for hit in hits[:top_k]:
        item_id = hit.get("item_id")
        image_url = hit.get("image_cdn_url") or hit.get("image_url") or ""
        evidence_url = hit.get("evidence_cdn_url") or hit.get("evidence_url") or ""
        url = hit.get("url") or (f"https://booth.pm/ja/items/{item_id}" if item_id else "")
        item = {
            "rank": hit.get("rank"),
            "item_id": item_id,
            "name": hit.get("name") or "",
            "url": url,
            "image_url": image_url,
            "hearts": hit.get("hearts"),
            "item_type": hit.get("item_type") or [],
            "style": hit.get("style") or [],
            "score": hit.get("score"),
        }
        if evidence_url and evidence_url != image_url:
            item["evidence_url"] = evidence_url
        items.append(item)

    return {
        "ok": True,
        "query_id": data.get("query_id"),
        "pool": data.get("pool"),
        "query": data.get("query"),
        "seconds": data.get("seconds"),
        "total": len(hits),
        "items": items,
    }


def compact_health(data: dict[str, Any]) -> dict[str, Any]:
    pools = data.get("pools") or {}
    compact_pools = {
        name: {
            "loaded": bool(info.get("loaded")),
            "n_items": info.get("n_items"),
            "n_rows": info.get("n_rows"),
        }
        for name, info in pools.items()
    }
    return {
        "ok": bool(data.get("ok")),
        "version": data.get("version"),
        "pools": compact_pools,
        "text": {
            "loaded": bool((data.get("text") or {}).get("loaded")),
            "beta": bool((data.get("text") or {}).get("beta")),
        },
        "errors": data.get("errors") or {},
    }


class BoothLensClient:
    def __init__(self, base_url: str, *, timeout: float, user_agent: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.user_agent = user_agent

    async def _request(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        timeout_seconds: float | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        request_headers = {
            "User-Agent": self.user_agent,
            "X-Booth-Client": "mcp",
        }
        if headers:
            request_headers.update(headers)
        read_timeout = timeout_seconds or self.timeout
        timeout = httpx.Timeout(
            connect=min(10.0, read_timeout),
            read=read_timeout,
            write=min(60.0, read_timeout),
            pool=min(10.0, read_timeout),
        )
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url,
                timeout=timeout,
                headers=request_headers,
            ) as client:
                response = await client.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise BoothLensAPIError("BOOTH Lens request timed out") from exc
        except httpx.HTTPError as exc:
            raise BoothLensAPIError(f"BOOTH Lens request failed: {exc}") from exc

        if response.status_code >= 400:
            retry_after = None
            raw_retry = response.headers.get("Retry-After")
            if raw_retry:
                try:
                    retry_after = int(raw_retry)
                except ValueError:
                    retry_after = None
            try:
                payload = response.json()
            except ValueError:
                payload = {}
            detail = payload.get("detail") if isinstance(payload, dict) else None
            message = detail or response.text[:500] or f"HTTP {response.status_code}"
            raise BoothLensAPIError(
                str(message),
                status=response.status_code,
                retry_after=retry_after,
            )

        try:
            return response.json()
        except ValueError as exc:
            raise BoothLensAPIError("BOOTH Lens returned invalid JSON") from exc

    async def search_text(
        self,
        query: str,
        *,
        pool: str,
        top_k: int,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        data = await self._request(
            "POST",
            "/api/text_search",
            headers=headers,
            json={"q": query, "pool": pool, "topk": top_k},
        )
        return compact_result(data, top_k)

    async def search_image_url(
        self,
        image_url: str,
        *,
        pool: str,
        top_k: int,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        data = await self._request(
            "POST",
            "/api/search_url",
            headers=headers,
            json={
                "url": image_url,
                "pool": pool,
                "topk": top_k,
            },
        )
        return compact_result(data, top_k)

    async def search_image(
        self,
        image: bytes,
        *,
        mime_type: str,
        pool: str,
        top_k: int,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        extension = "jpg"
        if "png" in mime_type:
            extension = "png"
        elif "webp" in mime_type:
            extension = "webp"
        files = {"files": (f"query.{extension}", image, mime_type)}
        data = {
            "pool": pool,
            "topk": str(top_k),
        }
        payload = await self._request(
            "POST",
            "/api/search",
            headers=headers,
            files=files,
            data=data,
        )
        return compact_result(payload, top_k)

    async def key_me(self, token: str) -> dict[str, Any]:
        return await self._request(
            "GET",
            "/api/key/me",
            headers={"Authorization": f"Bearer {token}"},
            timeout_seconds=5.0,
        )

    async def health(self) -> dict[str, Any]:
        data = await self._request("GET", "/api/health")
        return compact_health(data)
