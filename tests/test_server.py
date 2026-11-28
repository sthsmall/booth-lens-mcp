import asyncio

from booth_lens_mcp.config import Settings
from booth_lens_mcp.server import create_mcp


def test_tools_are_registered():
    mcp, _ = create_mcp(Settings(public_host="localhost"))
    tools = asyncio.run(mcp.list_tools())
    names = {tool.name for tool in tools}
    assert {"search_by_text", "search_by_image", "search_by_image_url", "health"} <= names


def test_pool_schema_is_an_enum():
    mcp, _ = create_mcp(Settings(public_host="localhost"))
    tools = asyncio.run(mcp.list_tools())
    by_name = {tool.name: tool for tool in tools}
    schema = by_name["search_by_text"].input_schema
    pool = schema["properties"]["pool"]
    assert pool["enum"] == ["clothing", "hair"]
