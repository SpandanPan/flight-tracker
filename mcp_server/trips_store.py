"""trips.json: the ONLY place trip data lives.

The MCP server is stateless (it remembers nothing between calls), so every operation does:
    load the file  ->  change it in memory  ->  write the file back.
Plain Python, no MCP in here, so it is easy to test.
"""
import json
import os
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

from airports import check_airport
from problems import ToolProblem

DEFAULT_PATH = Path(__file__).resolve().parent / "data" / "trips.json"


def store_path() -> Path:
    return Path(os.environ.get("WINGSPAN_TRIPS_FILE") or DEFAULT_PATH)


def load() -> list:
    path = store_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text() or "[]")
    except json.JSONDecodeError:
        raise ToolProblem(f"The trips file {path.name} is not valid JSON, so it was left untouched. Tell the user to fix or delete it; do not retry.")
    return data


def save(trips: list) -> None:
    path = store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(trips, f, indent=2)
    os.replace(tmp, path)  # swap in the new file in one step, so a crash never leaves half a file


def check_date(value: str) -> str:
    try:
        return date.fromisoformat((value or "").strip()).isoformat()
    except ValueError:
        raise ToolProblem(f"Invalid date {value!r}. Use YYYY-MM-DD, for example 2026-12-30.")


def find(trips: list, trip_id: str) -> dict:
    for trip in trips:
        if trip["id"] == (trip_id or "").strip():
            return trip
    ids = ", ".join(t["id"] for t in trips) or "none yet"
    raise ToolProblem(f"No trip with id {trip_id!r}. Existing trip ids: {ids}. Call trip_list to see them, or trip_add to create one.")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def add_trip(destination: str, trip_date: str, origin: str = "", title: str = "", note: str = "") -> dict:
    trips = load()
    number = 1 + max((int(t["id"][1:]) for t in trips), default=0)
    trip = {
        "id": f"t{number}",
        "title": (title or "").strip() or f"Trip to {check_airport(destination, 'destination')}",
        "origin": check_airport(origin, "origin") if origin else "",
        "destination": check_airport(destination, "destination"),
        "date": check_date(trip_date),
        "notes": [note.strip()] if note and note.strip() else [],
        "created_at": _now(),
        "updated_at": _now(),
    }
    trips.append(trip)
    save(trips)
    return trip


def list_trips() -> list:
    return load()


def get_trip(trip_id: str) -> dict:
    return find(load(), trip_id)


def update_trip(trip_id: str, title: str = "", trip_date: str = "", destination: str = "", add_note: str = "") -> dict:
    trips = load()
    trip = find(trips, trip_id)
    if not any([title, trip_date, destination, add_note]):
        raise ToolProblem("Nothing to update. Pass at least one of: title, date, destination, add_note.")
    if title.strip():
        trip["title"] = title.strip()
    if trip_date:
        trip["date"] = check_date(trip_date)
    if destination:
        trip["destination"] = check_airport(destination, "destination")
    if add_note and add_note.strip():
        trip["notes"].append(add_note.strip())
    trip["updated_at"] = _now()
    save(trips)
    return trip


def delete_trip(trip_id: str) -> dict:
    trips = load()
    trip = find(trips, trip_id)
    save([t for t in trips if t["id"] != trip["id"]])
    return trip
