import base64

import pytest

from booth_lens_mcp.api import compact_health, compact_result, decode_image_base64

PNG_1X1 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "/x8AAusB9Y9Zl1sAAAAASUVORK5CYII="
)


def test_decode_raw_base64():
    data, mime = decode_image_base64(PNG_1X1, max_bytes=1024)
    assert data.startswith(b"\x89PNG")
    assert mime == "image/jpeg"


def test_decode_data_url():
    data, mime = decode_image_base64(
        f"data:image/png;base64,{PNG_1X1}",
        max_bytes=1024,
    )
    assert data.startswith(b"\x89PNG")
    assert mime == "image/png"


def test_decode_rejects_non_image_data_url():
    with pytest.raises(ValueError):
        decode_image_base64(f"data:text/plain;base64,{PNG_1X1}", max_bytes=1024)


def test_decode_rejects_invalid_base64():
    with pytest.raises(ValueError):
        decode_image_base64("not base64 !!!", max_bytes=1024)


def test_compact_result_keeps_public_fields():
    data = {
        "query_id": "q1",
        "pool": "clothing",
        "query": "white blouse",
        "seconds": 0.3,
        "hits": [
            {
                "rank": 1,
                "item_id": 123,
                "name": "Blouse",
                "url": "https://booth.pm/ja/items/123",
                "image_url": "https://example.com/a.jpg",
                "hearts": 42,
                "score": 0.9,
            }
        ],
    }
    result = compact_result(data, 12)
    assert result["ok"] is True
    assert result["total"] == 1
    assert result["items"][0]["item_id"] == 123
    assert result["items"][0]["image_url"] == "https://example.com/a.jpg"
    assert result["items"][0]["url"] == "https://booth.pm/ja/items/123"


def test_compact_health():
    result = compact_health(
        {
            "ok": True,
            "version": "0.3.0",
            "pools": {"clothing": {"loaded": True, "n_items": 10}},
            "text": {"loaded": True, "beta": True},
        }
    )
    assert result["ok"] is True
    assert result["pools"]["clothing"]["loaded"] is True
