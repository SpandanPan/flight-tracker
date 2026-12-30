"""A big, boring catalog of small tools (about 110), so that "deferred tool loading" has something to defer.

These tools are SYNTHETIC filler for the demo: each is tiny and does a real calculation, but you would never put
this many near-identical tools in front of a model at once. That is exactly the problem tool search solves.

    27 airport_info_<code>         facts about one airport
    27 distance_from_<code>        km from that airport to another airport
    27 nearest_airports_to_<code>  the 3 closest known airports
    12 unit converters             km_to_miles, celsius_to_fahrenheit, ...
     8 date helpers                days_until, weekday_of, ...
     8 text helpers                word_count, slugify, ...
     4 flight maths                co2_for_km, flight_hours_for_km, ...
"""
import math
import re
from datetime import date, timedelta

from airports import AIRPORTS, check_airport
from problems import ToolProblem
from fastmcp.exceptions import ToolError


def _km(a: str, b: str) -> float:
    _, lat1, lon1 = AIRPORTS[a]
    _, lat2, lon2 = AIRPORTS[b]
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(h))


def _day(value: str) -> date:
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise ToolError(f"Invalid date {value!r}. Use YYYY-MM-DD, for example 2026-12-30.")


def _airport(code: str) -> str:
    try:
        return check_airport(code)
    except ToolProblem as problem:
        raise ToolError(str(problem)) from None


def register_catalog(mcp) -> int:
    """Add every catalog tool to the server. Returns how many were added."""
    count = 0

    def add(fn, name, description):
        nonlocal count
        mcp.tool(fn, name=name, description=description)
        count += 1

    # --- per-airport tools (27 x 3) -----------------------------------------------------------------------------
    for code, (city, lat, lon) in AIRPORTS.items():
        def info(code=code, city=city, lat=lat, lon=lon) -> dict:
            return {"code": code, "city": city, "latitude": lat, "longitude": lon}

        def distance(to: str, code=code) -> dict:
            target = _airport(to)
            return {"from": code, "to": target, "km": round(_km(code, target))}

        def nearest(code=code) -> dict:
            others = sorted((c for c in AIRPORTS if c != code), key=lambda c: _km(code, c))[:3]
            return {"airport": code, "nearest": [{"code": c, "city": AIRPORTS[c][0], "km": round(_km(code, c))} for c in others]}

        low = code.lower()
        add(info, f"airport_info_{low}", f"Facts about {city} airport ({code}): the city name and the airport's latitude and longitude.")
        add(distance, f"distance_from_{low}", f"Distance in km from {city} ({code}) to another airport. Argument 'to' is the other airport's 3-letter code.")
        add(nearest, f"nearest_airports_to_{low}", f"The 3 airports in the known list that are closest to {city} ({code}), with distances in km.")

    # --- unit converters (12) -----------------------------------------------------------------------------------
    for name, label, factor in [
        ("km_to_miles", "kilometres to miles", 0.621371), ("miles_to_km", "miles to kilometres", 1.609344),
        ("kg_to_pounds", "kilograms to pounds", 2.204623), ("pounds_to_kg", "pounds to kilograms", 0.453592),
        ("meters_to_feet", "metres to feet", 3.28084), ("feet_to_meters", "feet to metres", 0.3048),
    ]:
        def convert(value: float, factor=factor) -> dict:
            return {"result": round(value * factor, 4)}
        add(convert, name, f"Convert {label}. Argument 'value' is the number to convert.")

    def c_to_f(value: float) -> dict:
        return {"result": round(value * 9 / 5 + 32, 2)}

    def f_to_c(value: float) -> dict:
        return {"result": round((value - 32) * 5 / 9, 2)}

    def minutes_to_hours(value: float) -> dict:
        return {"result": round(value / 60, 4)}

    def hours_to_minutes(value: float) -> dict:
        return {"result": round(value * 60, 2)}

    def inr_to_usd(amount: float, rate: float) -> dict:
        if rate <= 0:
            raise ToolError("rate must be above 0: it is how many rupees one US dollar costs. Ask the user for today's rate.")
        return {"result": round(amount / rate, 2)}

    def usd_to_inr(amount: float, rate: float) -> dict:
        if rate <= 0:
            raise ToolError("rate must be above 0: it is how many rupees one US dollar costs. Ask the user for today's rate.")
        return {"result": round(amount * rate, 2)}

    add(c_to_f, "celsius_to_fahrenheit", "Convert degrees Celsius to degrees Fahrenheit.")
    add(f_to_c, "fahrenheit_to_celsius", "Convert degrees Fahrenheit to degrees Celsius.")
    add(minutes_to_hours, "minutes_to_hours", "Convert minutes to hours.")
    add(hours_to_minutes, "hours_to_minutes", "Convert hours to minutes.")
    add(inr_to_usd, "inr_to_usd", "Convert Indian rupees to US dollars at a rate you supply (rupees per dollar).")
    add(usd_to_inr, "usd_to_inr", "Convert US dollars to Indian rupees at a rate you supply (rupees per dollar).")

    # --- date helpers (8) ---------------------------------------------------------------------------------------
    def days_until(date_: str, today: str) -> dict:
        return {"days": (_day(date_) - _day(today)).days}

    def weekday_of(date_: str) -> dict:
        return {"weekday": _day(date_).strftime("%A")}

    def add_days(date_: str, days: int) -> dict:
        return {"date": (_day(date_) + timedelta(days=days)).isoformat()}

    def days_between(start: str, end: str) -> dict:
        return {"days": (_day(end) - _day(start)).days}

    def is_weekend(date_: str) -> dict:
        return {"weekend": _day(date_).weekday() >= 5}

    def month_name(date_: str) -> dict:
        return {"month": _day(date_).strftime("%B")}

    def iso_week(date_: str) -> dict:
        return {"week": _day(date_).isocalendar().week}

    def quarter_of(date_: str) -> dict:
        return {"quarter": (_day(date_).month - 1) // 3 + 1}

    add(days_until, "days_until", "Number of days from today's date until a trip date. Both arguments are YYYY-MM-DD ('today' must be supplied).")
    add(weekday_of, "weekday_of", "Name of the weekday (Monday, Tuesday, ...) for a YYYY-MM-DD date.")
    add(add_days, "add_days", "Add a number of days to a YYYY-MM-DD date and return the new date.")
    add(days_between, "days_between", "Number of days between a start date and an end date (both YYYY-MM-DD).")
    add(is_weekend, "is_weekend", "Say whether a YYYY-MM-DD date falls on a Saturday or Sunday.")
    add(month_name, "month_name", "Name of the month for a YYYY-MM-DD date.")
    add(iso_week, "iso_week", "ISO week number (1 to 53) for a YYYY-MM-DD date.")
    add(quarter_of, "quarter_of", "Calendar quarter (1 to 4) for a YYYY-MM-DD date.")

    # --- text helpers (8) ---------------------------------------------------------------------------------------
    def word_count(text: str) -> dict:
        return {"words": len(text.split())}

    def char_count(text: str) -> dict:
        return {"characters": len(text)}

    def slugify(text: str) -> dict:
        return {"slug": re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")}

    def title_case(text: str) -> dict:
        return {"text": text.title()}

    def upper_case(text: str) -> dict:
        return {"text": text.upper()}

    def lower_case(text: str) -> dict:
        return {"text": text.lower()}

    def reverse_text(text: str) -> dict:
        return {"text": text[::-1]}

    def extract_numbers(text: str) -> dict:
        return {"numbers": [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", text)]}

    add(word_count, "word_count", "Count the words in a piece of text.")
    add(char_count, "char_count", "Count the characters in a piece of text.")
    add(slugify, "slugify", "Turn text into a lowercase, dash-separated slug that is safe for file names and URLs.")
    add(title_case, "title_case", "Capitalise the first letter of every word in a piece of text.")
    add(upper_case, "upper_case", "Convert text to UPPER CASE.")
    add(lower_case, "lower_case", "Convert text to lower case.")
    add(reverse_text, "reverse_text", "Reverse the characters of a piece of text.")
    add(extract_numbers, "extract_numbers", "Pull every number out of a piece of text and return them as a list.")

    # --- flight maths (4) ---------------------------------------------------------------------------------------
    def co2_for_km(km: float) -> dict:
        return {"co2_kg": round(km * 0.12, 2), "note": "0.12 kg CO2 per passenger-km, a rough average"}

    def flight_hours_for_km(km: float) -> dict:
        return {"hours": round(km / 800 + 0.5, 2), "note": "800 km/h cruise plus 30 minutes for take-off and landing, a rough estimate"}

    def spend_per_km(amount_inr: float, km: float) -> dict:
        if km <= 0:
            raise ToolError("km must be above 0. Pass the total distance flown in kilometres.")
        return {"inr_per_km": round(amount_inr / km, 2)}

    def layover_ok(minutes: int, international: bool = False) -> dict:
        need = 120 if international else 60
        return {"enough": minutes >= need, "minimum_minutes": need, "note": "rule of thumb, not an airline rule"}

    add(co2_for_km, "co2_for_km", "Rough CO2 in kg for one passenger flying a distance in km (0.12 kg per km).")
    add(flight_hours_for_km, "flight_hours_for_km", "Rough flight time in hours for a distance in km.")
    add(spend_per_km, "spend_per_km", "Rupees paid per kilometre flown, from a total amount in rupees and a total distance in km.")
    add(layover_ok, "layover_ok", "Say whether a layover of a given number of minutes is long enough to connect (rule of thumb).")

    return count
