"""Contract tests for deferred tool loading. No LLM, no internet."""
import json

import pytest
from fastmcp.exceptions import ToolError

import server
from tool_search import build_prompt, compact_index, parse_names, tokens_estimate, WingspanSearch


async def names(client):
    return [t.name for t in await client.list_tools()]


async def search(client, query):
    result = await client.call_tool("search_tools", {"query": query})
    data = result.data if result.data is not None else json.loads(result.content[0].text)
    return [t["name"] for t in data]


async def test_only_two_tools_are_advertised(connect):
    async with connect("editor") as c:
        assert sorted(await names(c)) == ["call_tool", "search_tools"]


async def test_catalog_is_big(connect):
    async with connect("editor") as c:
        await c.list_tools()
    assert len(server.search.catalog) >= 100
    assert server.CATALOG_SIZE >= 100
    assert len(server.search.catalog) - server.CATALOG_SIZE >= 9      # the real tools: trips, weather, dashboards


async def test_deferral_shrinks_the_context(connect):
    async with connect("editor") as c:
        shown = await c.list_tools()
    assert tokens_estimate(shown) * 20 < tokens_estimate(server.search.catalog)


@pytest.mark.parametrize("query,expected", [
    ("weather forecast for an airport", "weather_at_airport"),
    ("save a new trip", "trip_add"),
    ("delete a trip", "trip_delete"),
    ("convert kilometres to miles", "km_to_miles"),
    ("celsius to fahrenheit", "celsius_to_fahrenheit"),
    ("what weekday is a date", "weekday_of"),
    ("facts about Kolkata airport", "airport_info_ccu"),
    ("design my own custom layout with a chart", "design_trip_ui"),
    ("which prefab components are available", "search_prefab_components"),
])
async def test_search_finds_the_right_tool(connect, query, expected):
    async with connect("read_only") as c:
        assert expected in await search(c, query)


async def test_search_returns_at_most_three_with_schemas(connect):
    async with connect("read_only") as c:
        result = await c.call_tool("search_tools", {"query": "trip"})
        data = result.data if result.data is not None else json.loads(result.content[0].text)
    assert 1 <= len(data) <= 3
    assert all("inputSchema" in t and "description" in t for t in data)


async def test_found_tool_can_be_called_through_call_tool(connect):
    async with connect("read_only") as c:
        r = await c.call_tool("call_tool", {"name": "km_to_miles", "arguments": {"value": 100}})
    assert r.data["result"] == 62.1371


async def test_permission_still_applies_to_hidden_write_tools(connect, trips_file):
    """The deferral layer must not become a back door around the role check."""
    async with connect("read_only") as c:
        with pytest.raises(ToolError, match="Permission denied"):
            await c.call_tool("call_tool", {"name": "trip_add", "arguments": {"destination": "CCU", "date": "2026-12-30"}})
    assert not trips_file.exists()


async def test_unknown_tool_error_points_back_to_search(connect):
    async with connect("read_only") as c:
        with pytest.raises(ToolError) as e:
            await c.call_tool("call_tool", {"name": "no_such_tool", "arguments": {}})
    assert "no_such_tool" in str(e.value)


async def test_catalog_tool_errors_tell_the_model_what_to_do(connect):
    async with connect("read_only") as c:
        with pytest.raises(ToolError, match="YYYY-MM-DD"):
            await c.call_tool("call_tool", {"name": "weekday_of", "arguments": {"date_": "tomorrow"}})
        with pytest.raises(ToolError, match="Ask the user"):
            await c.call_tool("call_tool", {"name": "inr_to_usd", "arguments": {"amount": 10, "rate": 0}})


# --- the optional LLM ranker (faked: no real LLM) -------------------------------------------------------------------

def test_parse_names_keeps_only_real_names_in_order():
    known = ["trip_add", "km_to_miles", "slugify"]
    assert parse_names("km_to_miles, nonsense, trip_add, km_to_miles", known) == ["km_to_miles", "trip_add"]
    assert parse_names("", known) == []


def test_prompt_is_compact_and_has_no_schemas(connect):
    tools = server.search.catalog or []
    if not tools:
        pytest.skip("catalog not loaded yet")
    prompt = build_prompt("weather", tools, 3)
    assert "weather_at_airport:" in prompt and "inputSchema" not in prompt
    assert len(prompt) < len(json.dumps([t.to_mcp_tool().model_dump() for t in tools]))


async def test_llm_ranker_is_used_when_it_answers(connect):
    async def fake(prompt):
        return "slugify, word_count"
    original = server.search.ask
    server.search.ask = fake
    try:
        async with connect("read_only") as c:
            assert await search(c, "anything at all") == ["slugify", "word_count"]
    finally:
        server.search.ask = original


async def test_llm_ranker_failure_falls_back_to_keywords(connect):
    async def broken(prompt):
        raise RuntimeError("no network")
    original = server.search.ask
    server.search.ask = broken
    try:
        async with connect("read_only") as c:
            assert "weather_at_airport" in await search(c, "weather forecast for an airport")
    finally:
        server.search.ask = original


async def test_llm_ranker_nonsense_falls_back_to_keywords(connect):
    async def nonsense(prompt):
        return "I think you should relax."
    original = server.search.ask
    server.search.ask = nonsense
    try:
        async with connect("read_only") as c:
            assert "weather_at_airport" in await search(c, "weather forecast for an airport")
    finally:
        server.search.ask = original
