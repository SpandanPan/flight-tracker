"""The agent's tools: plain Python functions the LLM can ask us to run.

An LLM can read text, but it cannot reliably add up numbers, measure a distance, or look at your
real bookings. These tools do that work in code, so the answer is exact instead of guessed.

Every tool has:
  * a name                 (what the model writes to call it)
  * a description          (tells the model WHEN to use it)
  * parameters             (a small schema: what arguments it takes)
  * a function             (does the work; on bad input it raises ToolError with a message that says how to fix it)

The model never runs a tool itself. It only writes {"tool_name": ..., "tool_args": ...}.
Our loop (agent.py) runs the function and sends the result back as the next message.
"""
from __future__ import annotations

import ast
import math
import operator
import smtplib
import ssl
import time
from email.message import EmailMessage
from pathlib import Path
from dataclasses import dataclass
from typing import Callable


class ToolError(Exception):
    """A problem with how the tool was called. The message goes back to the model so it can fix its next call."""


# ------------------------------------------------------------------ tool 1: search_flights
def search_flights(bookings: list, year: int | None = None, airline: str | None = None, platform: str | None = None,
                   origin: str | None = None, destination: str | None = None, include_cancelled: bool = False) -> dict:
    """Look up the user's real bookings. All filters are optional; leave a filter out to not filter on it."""
    if year is not None and not (1990 <= int(year) <= 2100):
        raise ToolError(f"year must look like 2026, you sent {year!r}.")
    for label, code in (("origin", origin), ("destination", destination)):
        if code is not None and not (isinstance(code, str) and len(code) == 3 and code.isalpha()):
            raise ToolError(f"{label} must be a 3-letter IATA airport code such as BLR or CCU, you sent {code!r}.")
    flights, kept = [], {}
    for b in bookings:
        if b.get("status") == "cancelled" and not include_cancelled:
            continue
        if airline and airline.lower() not in (b.get("airline") or "").lower():
            continue
        if platform and platform.lower() not in (b.get("platform") or "").lower():
            continue
        for s in b["segments"]:
            if year is not None and not s["date"].startswith(str(int(year))):
                continue
            if origin and s["from"] != origin.upper():
                continue
            if destination and s["to"] != destination.upper():
                continue
            key = b.get("pnr") or f"{b.get('date')}-{b.get('airline')}"   # a booking without a PNR is still listed once
            flights.append({"pnr": b.get("pnr"), "date": s["date"], "flight": s["flight"], "airline": b.get("airline"),
                            "from": s["from"], "to": s["to"], "km": s.get("km"), "status": b.get("status")})
            kept[key] = {"pnr": b.get("pnr"), "airline": b.get("airline"), "platform": b.get("platform"), "status": b.get("status"),
                         "net_paid_inr": b.get("net_paid_inr")}
    return {"flight_count": len(flights), "flights": flights,
            "bookings": list(kept.values()),
            "note": "Each booking is listed once under 'bookings'. Total spend = add up net_paid_inr over 'bookings' (not over 'flights')."}


# ------------------------------------------------------------------ tool 2: calculate
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv}
_FUNCS = {"sqrt": math.sqrt, "exp": math.exp, "log": math.log, "log10": math.log10, "abs": abs, "round": round,
          "min": min, "max": max, "sum": sum}
_NAMES = {"pi": math.pi, "e": math.e}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 1000:
            raise ToolError("Exponent too large (limit 1000).")
        return _OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        v = _eval(node.operand)
        return -v if isinstance(node.op, ast.USub) else v
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_eval(x) for x in node.elts]
    if isinstance(node, ast.Name) and node.id in _NAMES:
        return _NAMES[node.id]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and not node.keywords:
        return _FUNCS[node.func.id](*[_eval(a) for a in node.args])
    raise ToolError("Unsupported part in the expression. Use only numbers, + - * / ** % //, parentheses, "
                    f"lists like [1,2,3], the names pi and e, and the functions {', '.join(sorted(_FUNCS))}.")


def calculate(expression: str) -> dict:
    """Exact arithmetic. Use it for every sum, average, percentage or conversion."""
    if not isinstance(expression, str) or not expression.strip():
        raise ToolError('expression must be a non-empty string such as "6120 + 5480 + 4300".')
    try:
        value = _eval(ast.parse(expression.strip(), mode="eval"))
    except SyntaxError:
        raise ToolError(f"Could not read {expression!r} as arithmetic. Write it like 2 * (3 + 4) with no words or units.")
    except ZeroDivisionError:
        raise ToolError("Division by zero.")
    except (ValueError, OverflowError, TypeError) as e:
        raise ToolError(f"Could not compute {expression!r}: {e}.")
    if isinstance(value, float):
        value = round(value, 6)
    return {"expression": expression, "result": value}


# ------------------------------------------------------------------ tool 3: route_distance
# (latitude, longitude) of Indian airports. Approximate, good to a few km.
AIRPORTS = {
    "BLR": (13.1979, 77.7063), "CCU": (22.6547, 88.4467), "DEL": (28.5562, 77.1000), "BOM": (19.0896, 72.8656),
    "MAA": (12.9941, 80.1709), "HYD": (17.2403, 78.4294), "SXR": (33.9871, 74.7742), "IXJ": (32.6891, 74.8374),
    "RPR": (21.1804, 81.7388), "GAU": (26.1061, 91.5859), "PNQ": (18.5821, 73.9197), "GOI": (15.3808, 73.8314),
    "AMD": (23.0772, 72.6347), "COK": (10.1520, 76.4019), "LKO": (26.7606, 80.8893), "PAT": (25.5913, 85.0880),
    "BBI": (20.2444, 85.8178), "IXB": (26.6812, 88.3286), "JAI": (26.8242, 75.8122), "ATQ": (31.7096, 74.7973),
    "IXC": (30.6735, 76.7885), "TRV": (8.4821, 76.9201), "VTZ": (17.7212, 83.2245), "NAG": (21.0922, 79.0472),
    "IXR": (23.3143, 85.3217), "IMF": (24.7600, 93.8967), "IXL": (34.1359, 77.5465),
}
CO2_KG_PER_PASSENGER_KM = 0.12  # rough economy-class average; an estimate, not a measurement


def route_distance(origin: str, destination: str) -> dict:
    """Great-circle distance between two airports, plus a rough CO2 estimate for one passenger."""
    codes = []
    for label, code in (("origin", origin), ("destination", destination)):
        c = str(code or "").strip().upper()
        if c not in AIRPORTS:
            raise ToolError(f"Unknown airport code for {label}: {code!r}. Known codes: {', '.join(sorted(AIRPORTS))}.")
        codes.append(c)
    (la1, lo1), (la2, lo2) = AIRPORTS[codes[0]], AIRPORTS[codes[1]]
    p1, p2, dphi, dl = math.radians(la1), math.radians(la2), math.radians(la2 - la1), math.radians(lo2 - lo1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    km = round(2 * 6371 * math.asin(math.sqrt(a)))
    return {"origin": codes[0], "destination": codes[1], "km": km,
            "co2_kg_one_passenger": round(km * CO2_KG_PER_PASSENGER_KM),
            "assumption": f"CO2 uses {CO2_KG_PER_PASSENGER_KM} kg per passenger-km (rough estimate)."}


# ------------------------------------------------------------------ tool 4: send_email
# Gmail over SMTP with an App Password from .env (SMTP_USER, SMTP_APP_PASSWORD). The tool has NO "to" argument:
# mail only ever goes to EMAIL_TO (default: your own SMTP_USER address), so the agent can't be talked into mailing anyone else.
OUTBOX = Path(__file__).resolve().parent.parent.parent / "agent_logs" / "outbox"
APP_PASSWORD_HELP = ("Create a Gmail App Password (your Google account needs 2-Step Verification on): https://myaccount.google.com/apppasswords , "
                     "then put SMTP_USER=you@gmail.com and SMTP_APP_PASSWORD=<16 characters> in the .env file. No restart needed.")


def send_email(env: dict, subject: str, body: str) -> dict:
    """Email a short plain-text report to the user's own address."""
    if not isinstance(subject, str) or not subject.strip():
        raise ToolError("subject must be a short non-empty string, e.g. 'My flight spend'.")
    if not isinstance(body, str) or not body.strip():
        raise ToolError("body must be non-empty plain text.")
    subject = " ".join(subject.split())[:150]            # one line only: a newline in a header would be an injection
    if len(body) > 5000:
        raise ToolError(f"body is {len(body)} characters; keep it under 5000.")
    user = (env.get("SMTP_USER") or "").strip()
    to = (env.get("EMAIL_TO") or user).strip()
    if not to:
        raise ToolError("Email is not set up: SMTP_USER (and EMAIL_TO) are missing in .env. " + APP_PASSWORD_HELP + " Tell the user; do not retry.")
    footer = "\n\n-- Sent by the Wingspan agent"
    if str(env.get("EMAIL_DRY_RUN", "")).lower() in ("1", "true", "yes"):
        OUTBOX.mkdir(parents=True, exist_ok=True)
        path = OUTBOX / f"{time.strftime('%Y%m%d-%H%M%S')}.txt"
        path.write_text(f"To: {to}\nSubject: {subject}\n\n{body}{footer}\n", encoding="utf-8")
        return {"sent": False, "dry_run": True, "to": to, "subject": subject, "saved_to": str(path),
                "note": "EMAIL_DRY_RUN is on: the email was saved to a file, not sent."}
    password = (env.get("SMTP_APP_PASSWORD") or "").replace(" ", "")
    if not (user and password):
        raise ToolError("Email is not set up: SMTP_USER or SMTP_APP_PASSWORD is missing in .env. " + APP_PASSWORD_HELP + " Tell the user; do not retry.")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = user, to, subject
    msg.set_content(body + footer)
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30, context=ssl.create_default_context()) as smtp:
            smtp.login(user, password)
            smtp.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        raise ToolError("Gmail rejected the login. Use a 16-character App Password, not your normal password. " + APP_PASSWORD_HELP + " Tell the user; do not retry.")
    except (smtplib.SMTPException, OSError) as e:
        raise ToolError(f"Could not send the email ({type(e).__name__}: {e}). Tell the user; do not retry.")
    return {"sent": True, "to": to, "subject": subject, "characters": len(body)}


# ------------------------------------------------------------------ the registry the agent reads
@dataclass
class Tool:
    name: str
    description: str
    parameters: dict          # argument name -> short description (with type)
    fn: Callable
    needs_bookings: bool = False
    needs_env: bool = False      # the tool reads settings (.env) from the server, never from the model
    remote: bool = False         # runs on the MCP tool server (the agent loop sends it there), not in this process


TOOLS: dict[str, Tool] = {t.name: t for t in [
    Tool("search_flights",
         "Look up the user's real flight bookings. Returns matching flights plus the bookings they belong to (with net_paid_inr). "
         "Use this before answering anything about their flights, spend, airlines or routes. Cancelled bookings are left out unless include_cancelled is true.",
         {"year": "integer, optional: flight year, e.g. 2026", "airline": "string, optional: part of the airline name, e.g. IndiGo",
          "platform": "string, optional: part of the booking platform name, e.g. Yatra", "origin": "string, optional: 3-letter IATA code",
          "destination": "string, optional: 3-letter IATA code", "include_cancelled": "boolean, optional, default false"},
         search_flights, needs_bookings=True),
    Tool("calculate",
         "Exact arithmetic. ALWAYS use this for sums, averages, percentages and conversions; never do arithmetic yourself.",
         {"expression": 'string: e.g. "6120 + 5480 + 4300" or "1547 * 0.12"'},
         calculate),
    Tool("route_distance",
         "Great-circle distance in km between two airports, plus a rough CO2 estimate (kg) for one passenger.",
         {"origin": "string: 3-letter IATA code", "destination": "string: 3-letter IATA code"},
         route_distance),
    Tool("send_email",
         "Email a short plain-text report to the user's OWN address (you cannot choose the recipient). Use it only when the user asks to be emailed. "
         "Call it once, after you have the numbers from the other tools; every number in the email must come from a tool result. "
         "If it fails because email is not set up, do not retry: tell the user what the error says.",
         {"subject": "string: short subject line", "body": "string: plain text, a few lines, under 5000 characters"},
         send_email, needs_env=True),
    Tool("search_tools",
         "Search the TOOL SERVER, which holds about 120 more tools you cannot see: trips (list, add, update, delete), weather at an airport, "
         "airport facts, distances between airports, unit converters, date helpers and text helpers. Describe what you need in a few words; "
         "it returns up to 3 matching tools with their exact names and arguments. Then call the one you want directly by its name.",
         {"query": 'string: what you need, e.g. "weather forecast for an airport" or "save a trip"'},
         lambda query: None, remote=True),
]}


def tool_catalog() -> str:
    """The tool list as text for the system prompt: name, what it does, its arguments."""
    lines = []
    for t in TOOLS.values():
        args = "; ".join(f"{k} ({v})" for k, v in t.parameters.items())
        lines.append(f"- {t.name}: {t.description}\n    arguments: {args}")
    return "\n".join(lines)


def run_tool(name: str, args: dict, bookings: list, env: dict | None = None) -> tuple[bool, dict]:
    """Run one tool. Never raises: returns (ok, result). A failure comes back as {"error": "..."} for the model to read."""
    tool = TOOLS.get(name)
    if tool is None:
        return False, {"error": f"Unknown tool {name!r}. Available tools: {', '.join(TOOLS)}."}
    if not isinstance(args, dict):
        return False, {"error": "tool_args_json must be a JSON object such as {\"year\": 2026}."}
    if tool.remote:
        return False, {"error": f"{name} runs on the tool server; the agent loop sends it there."}
    unknown = [k for k in args if k not in tool.parameters]
    if unknown:
        return False, {"error": f"{name} has no argument {unknown}. Its arguments are: {', '.join(tool.parameters)}."}
    try:
        if tool.needs_bookings:
            result = tool.fn(bookings, **args)
        elif tool.needs_env:
            result = tool.fn(env or {}, **args)
        else:
            result = tool.fn(**args)
        return True, result
    except ToolError as e:
        return False, {"error": str(e)}
    except TypeError as e:  # missing / wrong-typed argument
        return False, {"error": f"Bad arguments for {name}: {e}. Arguments: {'; '.join(tool.parameters)}."}
