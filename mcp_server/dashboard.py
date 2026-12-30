"""The trip dashboard: a UI built with Prefab (a Python toolkit for UIs that compiles to a page).

`build_dashboard` turns plain data (trips + a weather forecast) into a PrefabApp. `save_page` renders it to ONE self-contained
HTML file (the renderer is bundled inside, so it needs no internet) that the Chrome plugin shows in an iframe.
"""
import re
import uuid
from datetime import date

from prefab_ui.app import PrefabApp
from prefab_ui.components import (Alert, AlertDescription, AlertTitle, Badge, Card, CardContent, CardHeader, CardTitle, Column, DataTable,
                                  DataTableColumn, Grid, Heading, Metric, Progress, Row, Text)

import trips_store as store

ID_RE = re.compile(r"^[a-f0-9]{10}$")
KEEP_PAGES = 10


def pick_trip(trips: list, trip_id: str = "", today: date = None):
    """The trip with this id, or else the next upcoming trip (earliest date from today on), or else the latest one."""
    if trip_id:
        return store.find(trips, trip_id)
    if not trips:
        return None
    today = today or date.today()
    upcoming = sorted((t for t in trips if t["date"] >= today.isoformat()), key=lambda t: t["date"])
    return upcoming[0] if upcoming else sorted(trips, key=lambda t: t["date"])[-1]


def build_dashboard(trips: list, trip: dict, forecast: dict, forecast_note: str, today: date = None) -> PrefabApp:
    today = today or date.today()
    days_left = (date.fromisoformat(trip["date"]) - today).days if trip else None
    rows = [{"id": t["id"], "title": t["title"], "route": f"{t['origin'] or '?'} → {t['destination']}", "date": t["date"], "notes": len(t["notes"])} for t in trips]
    with PrefabApp(title="Wingspan trip dashboard", mode="dark") as app:
        with Column(gap=5, css_class="p-6"):
            Heading("Wingspan trip dashboard", level=2)
            if trip is None:
                with Alert(variant="default"):
                    AlertTitle("No trips saved yet")
                    AlertDescription("Ask the agent to add a trip, then show the dashboard again.")
                return app
            with Grid(columns=3, gap=4):
                Metric(label="Trips saved", value=len(trips))
                Metric(label="Next trip", value=f"{trip['origin'] + ' → ' if trip['origin'] else ''}{trip['destination']}", description=f"{trip['title']} ({trip['id']})")
                Metric(label="Days to go", value=days_left if days_left >= 0 else 0, description=trip["date"] if days_left >= 0 else f"{trip['date']} (past)")
            with Card():
                with CardHeader():
                    CardTitle(f"Weather at {forecast['airport']} ({forecast['city']})" if forecast else "Weather")
                with CardContent():
                    with Column(gap=3):
                        if forecast:
                            for d in forecast["days"]:
                                with Row(gap=3, align="center"):
                                    Text(d["date"])
                                    Badge(d["conditions"], variant="secondary")
                                    Text(f"{round(d['temp_min_c'])}-{round(d['temp_max_c'])} °C")
                                    Text(f"rain {d['rain_chance_pct']}%")
                                Progress(value=d["rain_chance_pct"])
                            if forecast_note:
                                Text(forecast_note, css_class="text-muted-foreground")
                        else:
                            Text(forecast_note or "No forecast available.", css_class="text-muted-foreground")
            with Card():
                with CardHeader():
                    CardTitle(f"Notes saved on {trip['id']}")
                with CardContent():
                    with Column(gap=2):
                        if trip["notes"]:
                            for note in trip["notes"]:
                                Text(f"• {note}")
                        else:
                            Text("No notes yet.", css_class="text-muted-foreground")
            with Card():
                with CardHeader():
                    CardTitle("All trips")
                with CardContent():
                    DataTable(columns=[DataTableColumn(key="id", header="ID", sortable=True), DataTableColumn(key="title", header="Title", sortable=True),
                                       DataTableColumn(key="route", header="Route"), DataTableColumn(key="date", header="Date", sortable=True),
                                       DataTableColumn(key="notes", header="Notes", sortable=True)], rows=rows)
    return app


def pages_dir():
    path = store.store_path().parent / "dashboards"
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_page(app: PrefabApp) -> str:
    """Render the dashboard to one HTML file and return its id. Only the newest few pages are kept (each is a few MB)."""
    page_id = uuid.uuid4().hex[:10]
    (pages_dir() / f"{page_id}.html").write_text(app.html(renderer_mode="bundled"), encoding="utf-8")
    old = sorted(pages_dir().glob("*.html"), key=lambda p: p.stat().st_mtime, reverse=True)[KEEP_PAGES:]
    for p in old:
        p.unlink()
    return page_id


def read_page(page_id: str):
    if not ID_RE.match(page_id or ""):
        return None
    path = pages_dir() / f"{page_id}.html"
    return path.read_text(encoding="utf-8") if path.exists() else None


# ---- "the model designs the UI": it writes Prefab code, a sandbox runs it, we save the page --------------------------------

DESIGN_EXAMPLE = """from prefab_ui.app import PrefabApp
from prefab_ui.components import Badge, Card, CardContent, CardHeader, CardTitle, Column, Grid, Heading, Metric, Text

with PrefabApp(mode="dark") as app:
    with Column(gap=4, css_class="p-6"):
        Heading("My trips", level=2)
        with Grid(columns=2, gap=4):
            Metric(label="Trips saved", value=len(trips))
            Metric(label="Next stop", value=trips[0]["destination"] if trips else "none")
        for t in trips:
            with Card():
                with CardHeader():
                    CardTitle(t["title"])
                with CardContent():
                    Text(f'{t["date"]}: {len(t["notes"])} note(s)')"""


async def run_design_code(code: str, data: dict) -> PrefabApp:
    """Run model-written Prefab code in FastMCP's sandbox (Pyodide inside Deno, no network, no files) and return the UI it built."""
    from fastmcp.apps.generative import _execute_isolated
    app = await _execute_isolated(code, data)
    return app.model_copy(update={"mode": "dark"})
