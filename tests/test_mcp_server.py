import asyncio
import json

import pytest

pytest.importorskip("mcp")

from mcp import Client

from assistant import tools
from assistant.mcp_server import server


def ask(name, arguments):
    async def call():
        async with Client(server) as client:
            return await client.call_tool(name, arguments)

    return asyncio.run(call())


def test_only_read_only_tools_are_offered():
    async def listed():
        async with Client(server) as client:
            return (await client.list_tools()).tools

    offered = asyncio.run(listed())
    assert {tool.name for tool in offered} == set(tools.READ_ONLY)
    assert all(tool.annotations.read_only_hint for tool in offered)


def test_search_then_read_one_car():
    found = json.loads(ask("search_cars", {"make": ["jeep"]}).content[0].text)["cars"]
    assert [car["car"] for car in found] == ["2015 Jeep Wrangler"]
    read = json.loads(ask("car_details", {"listing_id": found[0]["listing_id"]}).content[0].text)
    assert read["listing_text"]
    assert "US safety records" in ask("car_recalls", {"listing_id": found[0]["listing_id"]}).content[0].text


def test_bad_calls_are_reported_not_raised():
    assert ask("car_details", {"listing_id": "x"}).is_error
    assert "no listing" in ask("car_details", {"listing_id": 9999}).content[0].text
    assert "at least one" in ask("search_cars", {}).content[0].text
