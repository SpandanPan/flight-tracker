"""Contract tests: they check what the server PROMISES to the agent. No LLM, no internet.

A "contract" is: which tools exist, what arguments they take, what they return, and what errors say.
If one of these tests fails, the agent's prompt or its tool calls would break.
"""
import json

import pytest

EXPECTED_TOOLS = {
    "weather_at_airport": {"required": ["airport"], "optional": ["date"]},
    "design_trip_ui": {"required": ["code"], "optional": ["airport"]},
    "search_prefab_components": {"required": [], "optional": ["query"]},
    "show_trip_dashboard": {"required": [], "optional": ["trip_id", "airport"]},
    "trip_list": {"required": [], "optional": []},
    "trip_get": {"required": ["trip_id"], "optional": []},
    "trip_add": {"required": ["destination", "date"], "optional": ["origin", "title", "note"]},
    "trip_update": {"required": ["trip_id"], "optional": ["title", "date", "destination", "add_note"]},
    "trip_delete": {"required": ["trip_id"], "optional": ["confirm"]},
}


async def call(client, tool, args=None):
    """Call a tool and return (is_error, text) without raising, so tests can look at error messages."""
    result = await client.call_tool(tool, args or {}, raise_on_error=False)
    return result.is_error, "".join(getattr(part, "text", "") for part in result.content)


# ---- 1. the tool list is a contract -------------------------------------------------------------------------

async def test_tool_list_and_schemas(connect):
    # Tools are deferred: the client lists only search_tools and call_tool, so fetch each real tool's schema by searching for it.
    tools = {}
    async with connect("editor") as client:
        for name in EXPECTED_TOOLS:
            found = (await client.call_tool("search_tools", {"query": name.replace("_", " ")})).data
            tools[name] = next(t for t in found if t["name"] == name)
    for name, tool in tools.items():
        assert len(tool["description"]) > 40, f"{name} needs a description the model can read"
        schema = tool["inputSchema"]
        assert sorted(schema.get("required", [])) == sorted(EXPECTED_TOOLS[name]["required"]), name
        assert sorted(schema["properties"]) == sorted(EXPECTED_TOOLS[name]["required"] + EXPECTED_TOOLS[name]["optional"]), name
        assert "headers" not in schema["properties"], "the role header must never be a model-visible argument"


# ---- 2. file CRUD: create, read, update, delete ---------------------------------------------------------------

async def test_trip_crud_roundtrip(connect, trips_file):
    async with connect("editor") as client:
        ok, text = await call(client, "trip_add", {"destination": "ccu", "date": "2026-12-30", "origin": "BLR", "note": "meeting Rina"})
        assert not ok
        trip = json.loads(text)
        assert trip["id"] == "t1" and trip["destination"] == "CCU" and trip["notes"] == ["meeting Rina"]

        ok, text = await call(client, "trip_update", {"trip_id": "t1", "add_note": "weather: sunny"})
        assert not ok and json.loads(text)["notes"] == ["meeting Rina", "weather: sunny"]

        ok, text = await call(client, "trip_get", {"trip_id": "t1"})
        assert not ok and json.loads(text)["title"] == "Trip to CCU"

        ok, _ = await call(client, "trip_delete", {"trip_id": "t1", "confirm": True})
        assert not ok
        ok, text = await call(client, "trip_list")
        assert not ok and json.loads(text) == {"count": 0, "trips": []}
    assert json.loads(trips_file.read_text()) == []  # the file really changed


# ---- 3. permission: a read-only caller cannot change data -----------------------------------------------------

@pytest.mark.parametrize("role", [None, "read_only"])
@pytest.mark.parametrize("tool,args", [
    ("trip_add", {"destination": "CCU", "date": "2026-12-30"}),
    ("trip_update", {"trip_id": "t1", "add_note": "x"}),
    ("trip_delete", {"trip_id": "t1", "confirm": True}),
])
async def test_read_only_caller_is_refused(connect, trips_file, role, tool, args):
    async with connect(role) as client:
        is_error, text = await call(client, tool, args)
    assert is_error
    assert "Permission denied" in text and "Do not retry" in text and "editor" in text
    assert not trips_file.exists(), "a refused call must not touch the file"


async def test_read_only_caller_can_still_read(connect):
    async with connect(None) as client:
        is_error, text = await call(client, "trip_list")
    assert not is_error and json.loads(text) == {"count": 0, "trips": []}


async def test_unknown_role_is_rejected(connect):
    async with connect("admin") as client:
        is_error, text = await call(client, "trip_list")
    assert is_error and "Unknown caller role" in text


# ---- 4. errors tell the model what to do next -----------------------------------------------------------------

async def test_delete_requires_confirmation(connect):
    async with connect("editor") as client:
        await call(client, "trip_add", {"destination": "DEL", "date": "2026-12-30"})
        is_error, text = await call(client, "trip_delete", {"trip_id": "t1"})
        assert is_error and "confirm=true" in text and "Ask the user" in text
        is_error, text = await call(client, "trip_list")
        assert json.loads(text)["count"] == 1  # still there


async def test_unknown_trip_error_points_to_trip_list(connect):
    async with connect("editor") as client:
        is_error, text = await call(client, "trip_get", {"trip_id": "t99"})
    assert is_error and "trip_list" in text and "t99" in text


async def test_bad_airport_error_lists_valid_codes(connect):
    async with connect("editor") as client:
        is_error, text = await call(client, "trip_add", {"destination": "LHR", "date": "2026-12-30"})
    assert is_error and "BLR" in text and "CCU" in text and "not supported" in text


async def test_bad_date_error_shows_the_format(connect):
    async with connect("editor") as client:
        is_error, text = await call(client, "trip_add", {"destination": "CCU", "date": "30 Dec"})
    assert is_error and "YYYY-MM-DD" in text


# ---- 5. the internet tool (the network call is faked) ---------------------------------------------------------

async def test_weather_for_a_date(connect, fake_weather):
    async with connect(None) as client:
        is_error, text = await call(client, "weather_at_airport", {"airport": "ccu", "date": "2026-12-30"})
    assert not is_error
    result = json.loads(text)
    assert result["airport"] == "CCU" and result["city"] == "Kolkata" and len(result["days"]) == 1
    assert result["days"][0]["summary"] == "2026-12-30: partly cloudy, 15-26 °C, rain chance 10%"
    assert fake_weather[0]["latitude"] == pytest.approx(22.6547)  # it asked for Kolkata's coordinates


async def test_weather_without_a_date_gives_three_days(connect, fake_weather):
    async with connect(None) as client:
        _, text = await call(client, "weather_at_airport", {"airport": "BLR"})
    assert [d["date"] for d in json.loads(text)["days"]] == ["2026-12-27", "2026-12-28", "2026-12-29"]


async def test_weather_date_out_of_range_error(connect, fake_weather):
    async with connect(None) as client:
        is_error, text = await call(client, "weather_at_airport", {"airport": "CCU", "date": "2027-06-01"})
    assert is_error and "2026-12-27 to 2027-01-11" in text and "leave the date out" in text


async def test_weather_service_down_error(connect, monkeypatch):
    import weather
    from problems import ToolProblem

    def down(url, params):
        raise ToolProblem("The weather service timed out. Try once more; if it fails again, tell the user and continue without weather.")
    monkeypatch.setattr(weather, "fetch_json", down)
    async with connect(None) as client:
        is_error, text = await call(client, "weather_at_airport", {"airport": "CCU"})
    assert is_error and "Try once more" in text


# ---- 6. stateless: nothing is remembered between connections, the file is the only memory ---------------------

async def test_state_lives_in_the_file_not_in_the_connection(connect):
    async with connect("editor") as first:
        await call(first, "trip_add", {"destination": "GAU", "date": "2026-12-31"})
    async with connect(None) as second:  # a brand-new connection
        _, text = await call(second, "trip_list")
    assert [t["destination"] for t in json.loads(text)["trips"]] == ["GAU"]
