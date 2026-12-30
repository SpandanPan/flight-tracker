"""Contract tests for the Prefab dashboard tool and its page route. No LLM, no internet (weather is faked)."""
import json
import re
from datetime import date

import httpx
import pytest

import dashboard
import trips_store as store
from fastmcp.exceptions import ToolError


async def show(connect, role="read_only", **arguments):
    async with connect(role) as c:
        return (await c.call_tool("call_tool", {"name": "show_trip_dashboard", "arguments": arguments})).data


def test_next_trip_is_the_earliest_upcoming_one():
    trips = [{"id": "t1", "date": "2026-01-01"}, {"id": "t2", "date": "2027-03-01"}, {"id": "t3", "date": "2027-02-01"}]
    assert dashboard.pick_trip(trips, today=date(2026, 12, 27))["id"] == "t3"
    assert dashboard.pick_trip(trips, today=date(2028, 1, 1))["id"] == "t2"      # all past: the latest one
    assert dashboard.pick_trip([], today=date(2026, 12, 27)) is None


async def test_dashboard_is_a_read_tool_and_returns_a_url(connect, fake_weather):
    store.add_trip("CCU", "2026-12-30", "BLR")
    result = await show(connect, "read_only")
    assert re.fullmatch(r"http://[\d.:a-z]+/dashboard/[a-f0-9]{10}", result["ui_url"])
    assert "t1 to CCU" in result["summary"] and "partly cloudy" in result["summary"]


async def test_the_page_is_served_and_contains_the_data(connect, fake_weather):
    store.add_trip("CCU", "2026-12-30", "BLR")
    store.update_trip("t1", add_note="2026-12-30: partly cloudy, 15-26 °C, rain chance 10%")
    result = await show(connect)
    page = httpx.get(result["ui_url"], timeout=20)
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    assert "Trip to CCU" in page.text and "partly cloudy, 15-26" in page.text     # trips and the saved note are baked into the page
    assert 'src="https://cdn.jsdelivr.net/npm/@prefecthq' not in page.text      # the renderer is bundled in the page: no CDN needed


async def test_page_route_rejects_bad_ids(connect, fake_weather):
    base = (await show(connect))["ui_url"].rsplit("/dashboard/", 1)[0]
    for bad in ("nope", "..%2F..%2Fetc%2Fpasswd", "0000000000"):
        assert httpx.get(f"{base}/dashboard/{bad}", timeout=10).status_code == 404


async def test_empty_trip_list_still_makes_a_page(connect, fake_weather):
    result = await show(connect)
    assert "0 trip(s) saved" in result["summary"]
    assert "No trips saved yet" in httpx.get(result["ui_url"], timeout=20).text


async def test_unknown_trip_id_error_says_what_to_do(connect, fake_weather):
    store.add_trip("CCU", "2026-12-30")
    async with connect("read_only") as c:
        with pytest.raises(ToolError, match="trip_list"):
            await c.call_tool("call_tool", {"name": "show_trip_dashboard", "arguments": {"trip_id": "t99"}})


async def test_weather_outage_does_not_break_the_dashboard(connect, monkeypatch):
    import weather
    from problems import ToolProblem

    def down(url, params):
        raise ToolProblem("The weather service timed out. Try once more.")
    monkeypatch.setattr(weather, "fetch_json", down)
    store.add_trip("CCU", "2026-12-30")
    result = await show(connect)
    assert result["ui_url"] and "Weather unavailable" in httpx.get(result["ui_url"], timeout=20).text


async def test_only_the_newest_pages_are_kept(connect, fake_weather):
    for _ in range(dashboard.KEEP_PAGES + 3):
        await show(connect)
    assert len(list(dashboard.pages_dir().glob("*.html"))) == dashboard.KEEP_PAGES


# ---- the model designs the UI (Prefab code written by the LLM, run in a sandbox) -------------------------------------

GOOD_CODE = '''from prefab_ui.app import PrefabApp
from prefab_ui.components import Column, Heading, Text
with PrefabApp(mode="dark") as app:
    with Column():
        Heading("Custom view")
        Text(f"{len(trips)} trip(s)")'''


async def design(connect, code, role="read_only"):
    async with connect(role) as c:
        return (await c.call_tool("call_tool", {"name": "design_trip_ui", "arguments": {"code": code}})).data


async def test_design_without_deno_says_how_to_fix_it(connect, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)
    with pytest.raises(ToolError) as e:
        await design(connect, GOOD_CODE)
    assert "brew install deno" in str(e.value) and "show_trip_dashboard" in str(e.value)


async def test_design_rejects_code_that_is_not_prefab(connect, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/deno")
    with pytest.raises(ToolError, match="search_prefab_components"):
        await design(connect, "print('hello')")


async def test_design_code_error_goes_back_to_the_model_with_next_steps(connect, monkeypatch, fake_weather):
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/deno")

    async def broken(code, data):
        raise RuntimeError("NameError: name 'Chart' is not defined")
    monkeypatch.setattr(dashboard, "run_design_code", broken)
    with pytest.raises(ToolError) as e:
        await design(connect, GOOD_CODE)
    assert "NameError" in str(e.value) and "call design_trip_ui again" in str(e.value)


async def test_wrong_chart_import_gets_a_hint_with_the_right_module(connect, monkeypatch, fake_weather):
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/deno")

    async def broken(code, data):
        raise ImportError("cannot import name 'BarChart' from 'prefab_ui.components'")
    monkeypatch.setattr(dashboard, "run_design_code", broken)
    with pytest.raises(ToolError) as e:
        await design(connect, GOOD_CODE)
    assert "prefab_ui.components.charts" in str(e.value) and "call design_trip_ui again" in str(e.value)


def test_chart_example_in_the_tool_description_really_builds():
    from prefab_ui.app import PrefabApp
    from prefab_ui.components.charts import BarChart, ChartSeries
    forecast = {"days": [{"date": "2026-12-30", "rain_chance_pct": 20}, {"date": "2026-12-31", "rain_chance_pct": 60}]}
    with PrefabApp(mode="dark") as app:
        BarChart(data=[{"day": d["date"], "rain": d["rain_chance_pct"]} for d in forecast["days"]],
                 series=[ChartSeries(data_key="rain", label="Rain chance %")], x_axis="day")
    assert app.to_json()


async def test_design_success_saves_and_serves_the_page(connect, monkeypatch, fake_weather):
    """The sandbox (Deno) is replaced by plain exec in this test; everything after it is the real code path."""
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/deno")
    store.add_trip("CCU", "2026-12-30")

    async def run_here(code, data):
        scope = dict(data)
        exec(code, scope)
        return scope["app"].model_copy(update={"mode": "dark"})
    monkeypatch.setattr(dashboard, "run_design_code", run_here)
    result = await design(connect, GOOD_CODE)
    page = httpx.get(result["ui_url"], timeout=20)
    assert page.status_code == 200 and "Custom view" in page.text and "1 trip(s)" in page.text      # the model's code saw the real trips


async def test_prefab_component_lookup_is_available_to_read_only(connect):
    async with connect("read_only") as c:
        text = (await c.call_tool("call_tool", {"name": "search_prefab_components", "arguments": {"query": "Metric"}})).data
    assert "Metric" in str(text)


async def test_trips_route_feeds_the_home_page_chart(connect, fake_weather):
    store.add_trip("CCU", "2026-12-30")
    base = (await show(connect))["ui_url"].rsplit("/dashboard/", 1)[0]
    body = httpx.get(f"{base}/trips", timeout=10)
    assert body.json()["count"] == 1 and body.json()["trips"][0]["destination"] == "CCU"
    assert "access-control-allow-origin" not in body.headers      # ordinary web pages cannot read your trips
