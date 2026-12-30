"""The Wingspan Trips MCP server (Step 2: trip tools, file CRUD, weather, permissions).

Run it:   python3 mcp_server/server.py        (listens on http://127.0.0.1:8000/mcp)

Six tools:
  weather_at_airport   internet     read
  trip_list, trip_get                file         read
  trip_add, trip_update, trip_delete  file        WRITE (refused unless the caller's role is "editor")
"""
import os
import shutil
import sys
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # lets `python3 mcp_server/server.py` find its sibling files

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import CurrentHeaders

from datetime import date

import dashboard
import policy
import trips_store as store
import weather
from catalog_tools import register_catalog
from config import setting
from problems import ToolProblem
from tool_search import WingspanSearch, gemini_ask

mcp = FastMCP(
    "Wingspan Trips",
    instructions=(
        "Trip planner for the Wingspan agent: airport weather, a saved list of trips and notes, and about 110 small "
        "helper tools (airport facts, distances, unit converters, date and text helpers). "
        "You only see search_tools and call_tool: search for the tool you need, then call it by name with call_tool."
    ),
)


@contextmanager
def tool_errors():
    """Turn our explainable problems into MCP tool errors (the model sees the message)."""
    try:
        yield
    except ToolProblem as problem:
        raise ToolError(str(problem)) from None


def allow(tool: str, headers: dict) -> None:
    # CurrentHeaders hides the Authorization header on purpose, so read it explicitly here
    from fastmcp.server.dependencies import get_http_headers
    full = dict(headers or {})
    full.update(get_http_headers(include={"authorization"}))
    policy.require_role(tool, policy.role_from_headers(full))


@mcp.tool
def weather_at_airport(airport: str, date: str = "", headers: dict = CurrentHeaders()) -> dict:
    """Get the weather forecast for an Indian airport from the internet (Open-Meteo).
    airport: 3-letter IATA code, e.g. CCU. date: optional YYYY-MM-DD within the next 16 days; leave empty for the next 3 days.
    Returns the days with conditions, min/max °C and rain chance, plus a one-line 'summary' per day that is ready to save as a trip note."""
    with tool_errors():
        allow("weather_at_airport", headers)
        return weather.weather_at_airport(airport, date)


@mcp.tool
def show_trip_dashboard(trip_id: str = "", airport: str = "", headers: dict = CurrentHeaders()) -> dict:
    """SHOW the user a visual trip dashboard (a Prefab UI in the Wingspan plugin): trip summary, weather forecast, saved notes and all trips.
    trip_id: optional; default is the next upcoming trip. airport: optional 3-letter code for the weather; default is the trip's destination.
    Call it LAST, after you have saved any notes, so the dashboard shows them. It only reads data. Returns {"dashboard_id", "ui_url", "summary"}."""
    with tool_errors():
        allow("show_trip_dashboard", headers)
        trips = store.list_trips()
        trip = dashboard.pick_trip(trips, trip_id)
        forecast, note = None, ""
        if trip:
            code = airport or trip["destination"]
            try:
                forecast = weather.weather_at_airport(code, trip["date"])
            except ToolProblem:
                try:
                    forecast = weather.weather_at_airport(code)
                    note = f"The trip date {trip['date']} is outside the 16-day forecast, so this shows the next 3 days."
                except ToolProblem as problem:
                    note = f"Weather unavailable: {problem}"
        page_id = dashboard.save_page(dashboard.build_dashboard(trips, trip, forecast, note))
        try:                                   # the address the caller used to reach this server (so the plugin can open the page)
            from fastmcp.server.dependencies import get_http_request
            base = str(get_http_request().base_url).rstrip("/")
        except Exception:
            base = f"http://127.0.0.1:{os.environ.get('MCP_PORT', '8000')}"
        parts = [f"{len(trips)} trip(s) saved"]
        if trip:
            parts.append(f"showing {trip['id']} to {trip['destination']} on {trip['date']} with {len(trip['notes'])} note(s)")
        if forecast:
            parts.append(forecast["days"][0]["summary"])
        return {"dashboard_id": page_id, "ui_url": f"{base}/dashboard/{page_id}", "title": "Trip dashboard", "summary": "; ".join(parts)}


@mcp.tool
def search_prefab_components(query: str = "", headers: dict = CurrentHeaders()) -> str:
    """Look up the Prefab UI components (Card, Grid, Metric, DataTable, BarChart ...) you can use in design_trip_ui: their import paths and arguments.
    query: a component name or topic such as "chart" or "Metric". Empty = a compact list of every component. Read this BEFORE writing design_trip_ui code."""
    with tool_errors():
        allow("search_prefab_components", headers)
        from prefab_ui.generative import search_components
        return search_components(query.strip() or None, detail=bool(query.strip()))


DESIGN_DESCRIPTION = (
    "DESIGN your own UI: write Prefab Python code and the user sees it in the plugin. Use this when the user wants a specific layout, a chart, or a custom view "
    "(otherwise show_trip_dashboard is the standard dashboard). The code runs in a sandbox and can use these globals: "
    "trips (list of {id,title,origin,destination,date,notes:[str],...}), forecast ({airport,city,days:[{date,conditions,temp_min_c,temp_max_c,rain_chance_pct,summary}]} or None), "
    "today (YYYY-MM-DD string). The outermost block must be `with PrefabApp(mode=\"dark\") as app:`. Look components up with search_prefab_components first. "
    "CHARTS live in a separate module: `from prefab_ui.components.charts import BarChart, ChartSeries` (also LineChart, PieChart, AreaChart); "
    "e.g. BarChart(data=[{\"day\": d[\"date\"], \"rain\": d[\"rain_chance_pct\"]} for d in forecast[\"days\"]], series=[ChartSeries(data_key=\"rain\", label=\"Rain chance %\")], x_axis=\"day\"). Example:\n\n"
    + dashboard.DESIGN_EXAMPLE +
    "\n\nReturns {dashboard_id, ui_url, summary}. If the code fails, the error says what to fix: correct the code and call again."
)


CHART_NAMES = ("AreaChart", "BarChart", "ChartSeries", "LineChart", "PieChart", "RadarChart", "RadialChart", "ScatterChart", "Sparkline", "WaterfallChart")


def chart_hint(message: str) -> str:
    """If the model imported a chart from the wrong module, say where charts live."""
    for name in CHART_NAMES:
        if f"import name '{name}'" in message:
            return f" Hint: {name} is not in prefab_ui.components; use `from prefab_ui.components.charts import {name}, ChartSeries`."
    return ""


@mcp.tool(description=DESIGN_DESCRIPTION)
async def design_trip_ui(code: str, airport: str = "", headers: dict = CurrentHeaders()) -> dict:
    with tool_errors():
        allow("design_trip_ui", headers)
        if shutil.which("deno") is None:
            raise ToolProblem("The UI sandbox needs Deno and it is not installed on this computer. Do not retry. Tell the user to run 'brew install deno' "
                              "and restart the tool server, then use show_trip_dashboard (the standard dashboard) for now.")
        if not code.strip() or "PrefabApp" not in code:
            raise ToolProblem("code must be Prefab Python code whose outermost block is `with PrefabApp(mode=\"dark\") as app:`. Call search_prefab_components, then try again.")
        trips = store.list_trips()
        forecast = None
        target = airport or (dashboard.pick_trip(trips) or {}).get("destination", "")
        if target:
            try:
                forecast = weather.weather_at_airport(target)
            except ToolProblem:
                forecast = None
        try:
            app = await dashboard.run_design_code(code, {"trips": trips, "forecast": forecast, "today": date.today().isoformat()})
        except Exception as e:
            hint = chart_hint(str(e))
            raise ToolProblem(f"Your Prefab code failed: {str(e).strip()[-600:]}.{hint} Fix the code (check names with search_prefab_components) and call design_trip_ui again; "
                              "after two failures call show_trip_dashboard instead.") from None
        page_id = dashboard.save_page(app)
        try:
            from fastmcp.server.dependencies import get_http_request
            base = str(get_http_request().base_url).rstrip("/")
        except Exception:
            base = f"http://127.0.0.1:{os.environ.get('MCP_PORT', '8000')}"
        return {"dashboard_id": page_id, "ui_url": f"{base}/dashboard/{page_id}", "title": "UI designed by the model", "summary": f"custom UI built from {len(trips)} trip(s)"}


@mcp.tool
def trip_list(headers: dict = CurrentHeaders()) -> dict:
    """List all saved trips (id, title, origin, destination, date, notes). Use it first to find a trip's id.
    Returns {"count": N, "trips": [...]}."""
    with tool_errors():
        allow("trip_list", headers)
        trips = store.list_trips()
        return {"count": len(trips), "trips": trips}


@mcp.tool
def trip_get(trip_id: str, headers: dict = CurrentHeaders()) -> dict:
    """Get one saved trip by its id (for example 't1')."""
    with tool_errors():
        allow("trip_get", headers)
        return store.get_trip(trip_id)


@mcp.tool
def trip_add(destination: str, date: str, origin: str = "", title: str = "", note: str = "", headers: dict = CurrentHeaders()) -> dict:
    """Save a new trip. CHANGES DATA: needs the editor role.
    destination: 3-letter IATA code, e.g. CCU. date: YYYY-MM-DD. origin, title and note are optional. Returns the new trip including its id."""
    with tool_errors():
        allow("trip_add", headers)
        return store.add_trip(destination, date, origin, title, note)


@mcp.tool
def trip_update(trip_id: str, title: str = "", date: str = "", destination: str = "", add_note: str = "", headers: dict = CurrentHeaders()) -> dict:
    """Save a note on a saved trip (add_note, for example the weather forecast) and/or change its title, date or destination. Update, edit or annotate a trip.
    CHANGES DATA: needs the editor role. Pass only what should change. Returns the updated trip."""
    with tool_errors():
        allow("trip_update", headers)
        return store.update_trip(trip_id, title, date, destination, add_note)


@mcp.tool
def trip_delete(trip_id: str, confirm: bool = False, headers: dict = CurrentHeaders()) -> dict:
    """Permanently delete a saved trip. CHANGES DATA: needs the editor role AND confirm=true.
    Only set confirm=true after the user has said yes to deleting this trip."""
    with tool_errors():
        allow("trip_delete", headers)
        if not confirm:
            raise ToolProblem(f"Deletion not done: confirm is false. Ask the user whether to delete trip {trip_id!r}; only after they say yes, call trip_delete again with confirm=true.")
        return store.delete_trip(trip_id)


# --- deferred tool loading --------------------------------------------------------------------------------------
# The catalog tools are filler to make the catalog big. Registered AFTER the six real tools above.
CATALOG_SIZE = register_catalog(mcp)

# TOOL_SEARCH=bm25 (default) ranks with keywords only; TOOL_SEARCH=llm asks a small Gemini model to rank.
# TOOL_DEFER=off advertises every tool (for comparing token counts).
search = WingspanSearch(
    max_results=3,
    hide=setting("TOOL_DEFER", "on").lower() != "off",
    ask=gemini_ask if setting("TOOL_SEARCH", "bm25").lower() == "llm" else None,
)
mcp.add_transform(search)


@mcp.custom_route("/dashboard/{page_id}", methods=["GET"])
async def dashboard_page(request):
    """Serves a dashboard page that show_trip_dashboard made. Plain HTTP: the Chrome plugin shows it in an iframe."""
    from starlette.responses import HTMLResponse, JSONResponse
    html = dashboard.read_page(request.path_params["page_id"])
    if html is None:
        return JSONResponse({"error": "no such dashboard (ask the agent to show the dashboard again)"}, status_code=404)
    return HTMLResponse(html)


@mcp.custom_route("/trips", methods=["GET"])
async def trips_route(request):
    """Plain HTTP, read-only: the saved trips, for the home page chart in the extension. No CORS header, so ordinary web pages cannot read it."""
    from starlette.responses import JSONResponse
    try:
        trips = store.list_trips()
    except ToolProblem as problem:
        return JSONResponse({"error": str(problem)}, status_code=500)
    return JSONResponse({"count": len(trips), "trips": trips})


@mcp.custom_route("/stats", methods=["GET"])
async def stats(request):
    """Plain HTTP (not an MCP tool): how many tools the model is shown versus how many exist. The agent's meter reads this."""
    from starlette.responses import JSONResponse
    from tool_search import tokens_estimate
    shown = await mcp.list_tools()
    return JSONResponse({
        "advertised": len(shown), "catalog": len(search.catalog), "deferred": search.hide,
        "search": "llm" if search.ask else "bm25",
        "tokens_advertised": tokens_estimate(shown), "tokens_if_all_listed": tokens_estimate(search.catalog),
    })


if __name__ == "__main__":
    mcp.run(transport="http", host="127.0.0.1", port=int(os.environ.get("MCP_PORT", "8000")))
