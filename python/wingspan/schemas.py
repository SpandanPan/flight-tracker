"""Pydantic models for every JSON reply Wingspan asks an LLM for.

Strict models for each reply, plus semantic checks a JSON Schema can't express:
  * dates must be real calendar dates (2026-02-30 fails), departure times real clock times
  * a segment can't start and end at the same airport
  * a non-flight email must have no segments, PNRs or price; a flight booking needs at least one segment
  * an answer in INR / flights / bookings / km must carry a numeric value
  * the year-in-review chapters must be in date order

The JSON Schema sent to each provider is generated from these models (json_schema_for), so the
Pydantic models are the single source of truth.

    from wingspan.schemas import validate_reply
    ok, errors, model = validate_reply("booking", data)
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Annotated, Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator, model_validator

Pnr = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9]{6}$")]
Iata = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]


class Strict(BaseModel):
    # strict: no silent coercion ("5695" stays a string and fails a number field); forbid unknown keys
    model_config = ConfigDict(strict=True, extra="forbid")


# ---------------------------------------------------------------- booking extraction
class Segment(Strict):
    flight: Annotated[str, StringConstraints(pattern=r"^[A-Z0-9]{2} [0-9]{1,4}$")] = Field(description='e.g. "6E 417"')
    from_: Iata = Field(alias="from", description="IATA code")
    to: Iata
    date: Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")] = Field(description="Departure date YYYY-MM-DD")
    departure_time: Optional[Annotated[str, StringConstraints(pattern=r"^\d{2}:\d{2}$")]]

    @field_validator("date")
    @classmethod
    def real_date(cls, v: str) -> str:
        d = date.fromisoformat(v)  # raises for 2026-02-30
        if not (2015 <= d.year <= 2040):
            raise ValueError(f"year {d.year} looks wrong for a flight")
        return v

    @field_validator("departure_time")
    @classmethod
    def real_time(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            datetime.strptime(v, "%H:%M")  # raises for 25:70
        return v

    @model_validator(mode="after")
    def different_airports(self) -> "Segment":
        if self.from_ == self.to:
            raise ValueError(f"from and to are both {self.to}")
        return self


class Booking(Strict):
    is_flight_booking: bool = Field(description="true only for a flight ticket, itinerary or schedule change")
    platform: Optional[str] = Field(description="Where it was bought: ixigo, MakeMyTrip, SmartBuy, Yatra, IndiGo, Air India Express…")
    pnrs: list[Pnr] = Field(description="Airline PNRs (6 characters), one per airline booking")
    passengers: list[str]
    total_paid_inr: Optional[Annotated[float, Field(ge=0)]] = Field(description="Amount actually paid after discounts and fees; null if the email shows no price")
    segments: list[Segment]

    @model_validator(mode="after")
    def consistent(self) -> "Booking":
        if not self.is_flight_booking and (self.segments or self.pnrs or self.total_paid_inr is not None):
            raise ValueError("is_flight_booking is false, so segments and pnrs must be empty and total_paid_inr null")
        if self.is_flight_booking and not self.segments:
            raise ValueError("is_flight_booking is true but there are no segments")
        if len(set(self.pnrs)) != len(self.pnrs):
            raise ValueError("pnrs contains duplicates")
        return self


# ---------------------------------------------------------------- ask wingspan
class KeyFigure(Strict):
    label: str
    value: str


class Answer(Strict):
    answer: Annotated[str, StringConstraints(min_length=1, max_length=1500)] = Field(description="Friendly answer, 1-4 short sentences. Streamed to the user first.")
    value: Optional[Union[float, str]] = Field(description="The single headline result: a number, a route like BLR-CCU, or a name")
    unit: Literal["INR", "flights", "bookings", "km", "route", "airline", "city", "platform", "date", "none"]
    key_figures: list[KeyFigure] = Field(max_length=4)
    referenced_pnrs: list[Pnr]
    follow_up_questions: list[str] = Field(max_length=3)

    @model_validator(mode="after")
    def numeric_units(self) -> "Answer":
        if self.unit in ("INR", "flights", "bookings", "km") and not isinstance(self.value, float):
            raise ValueError(f'unit is "{self.unit}", so value must be a number, got {self.value!r}')
        if self.unit == "route" and not (isinstance(self.value, str) and re.fullmatch(r"[A-Z]{3}-[A-Z]{3}", self.value)):
            raise ValueError(f'unit is "route", so value must look like BLR-CCU, got {self.value!r}')
        return self


# ---------------------------------------------------------------- your flying year
class Chapter(Strict):
    when: str = Field(description="Month and year, e.g. Jun 2026")
    headline: Annotated[str, StringConstraints(max_length=90)]


class Superlative(Strict):
    label: Annotated[str, StringConstraints(max_length=40)]
    value: Annotated[str, StringConstraints(max_length=40)]


_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


class Wrapped(Strict):
    title: Annotated[str, StringConstraints(min_length=3, max_length=80)] = Field(description='Catchy title, e.g. "18 Months, 11 Take-offs"')
    persona: Annotated[str, StringConstraints(min_length=3, max_length=60)] = Field(description='A fun traveller persona, e.g. "The Bengaluru–Kolkata Commuter"')
    story: Annotated[str, StringConstraints(min_length=200, max_length=1800)] = Field(description="120-250 words, 2-3 short paragraphs separated by a blank line, second person, warm and witty, using real numbers from the stats")
    chapters: list[Chapter] = Field(min_length=2, max_length=6)
    superlatives: list[Superlative] = Field(min_length=3, max_length=5)
    closing_line: Annotated[str, StringConstraints(max_length=160)] = Field(description="One upbeat sign-off sentence looking ahead")

    @model_validator(mode="after")
    def chapters_in_order(self) -> "Wrapped":
        keys = []
        for c in self.chapters:
            m = re.match(r"([A-Za-z]{3})[a-z]*\.?\s+(\d{4})", c.when.strip())
            if m and m.group(1).lower() in _MONTHS:
                keys.append((int(m.group(2)), _MONTHS[m.group(1).lower()]))
        if keys != sorted(keys):
            raise ValueError("chapters must be in date order")
        return self


# ---------------------------------------------------------------- one step of the agent
class AgentStep(Strict):
    """What the agent LLM must reply with on every turn: its reasoning, then EITHER a tool call OR the final answer."""
    thought: str = Field(min_length=3, description="One or two sentences: what you know so far and why you take this action")
    action: Literal["call_tool", "final_answer"]
    tool_name: Optional[str] = Field(description="Required when action is call_tool, else null")
    tool_args_json: Optional[str] = Field(description='Required when action is call_tool: the arguments as a JSON object string, e.g. "{\\"year\\": 2026}". Else null')
    final_answer: Optional[str] = Field(description="Required when action is final_answer, else null")

    @model_validator(mode="after")
    def consistent(self) -> "AgentStep":
        from .agent_tools import TOOLS  # imported here: agent_tools has no dependency on this file
        if self.action == "call_tool":
            # a tool found with search_tools lives on the tool server: the agent loop checks it was really discovered
            if self.tool_name not in TOOLS and not re.fullmatch(r"[a-z][a-z0-9_]*", self.tool_name or ""):
                raise ValueError(f"tool_name must be one of {', '.join(TOOLS)} or the exact name of a tool that search_tools returned, got {self.tool_name!r}")
            try:
                args = json.loads(self.tool_args_json or "{}")
            except json.JSONDecodeError as e:
                raise ValueError(f"tool_args_json is not valid JSON ({e.msg})")
            if not isinstance(args, dict):
                raise ValueError("tool_args_json must be a JSON object, e.g. {\"year\": 2026}")
            if self.final_answer:
                raise ValueError("final_answer must be null when action is call_tool")
        else:
            if not (self.final_answer or "").strip():
                raise ValueError("final_answer is required when action is final_answer")
            if self.tool_name or self.tool_args_json:
                raise ValueError("tool_name and tool_args_json must be null when action is final_answer")
        return self


MODELS: dict[str, type[BaseModel]] = {"booking": Booking, "answer": Answer, "wrapped": Wrapped, "agent_step": AgentStep}


_TYPE_TAGS = {"int", "float", "str", "bool", "none", "union", "list", "dict", "function-after", "function-plain"}


def _path(loc: tuple) -> str:
    out = "$"
    for part in loc:
        if isinstance(part, int):
            out += f"[{part}]"
        elif str(part) in _TYPE_TAGS or str(part).startswith(("function-", "constrained-", "literal[")):
            continue  # Pydantic's union-member / validator tags, not real keys
        else:
            out += "." + ("from" if part == "from_" else str(part))
    return out


def validate_reply(schema: str, data: Any) -> tuple[bool, list[str], Optional[BaseModel]]:
    """Validate parsed JSON against one of the models. Returns (ok, errors, model)."""
    if schema not in MODELS:
        raise KeyError(f"unknown schema {schema!r}; use one of {sorted(MODELS)}")
    try:
        return True, [], MODELS[schema].model_validate(data)
    except ValidationError as e:
        by_path: dict[str, list[str]] = {}
        for err in e.errors(include_url=False):
            msg = err["msg"].removeprefix("Value error, ")
            by_path.setdefault(_path(err["loc"]), [])
            if msg not in by_path[_path(err["loc"])]:
                by_path[_path(err["loc"])].append(msg)
        errors = []
        for path, msgs in by_path.items():
            # a union field (number | null, number | string | null) fails once per member: say it once
            if len(msgs) > 1 and all(m.startswith("Input should be") for m in msgs):
                kinds = [m.removeprefix("Input should be a valid ").removeprefix("Input should be ") for m in msgs]
                errors.append(f"{path}: Input should be one of: {', '.join(kinds)} (got the wrong type)")
            else:
                errors.extend(f"{path}: {m}" for m in msgs)
        return False, errors, None


def parse_reply(text: str) -> tuple[Optional[Any], Optional[str]]:
    """Pull the JSON object out of a model reply (tolerates ```json fences and stray prose)."""
    t = (text or "").strip()
    m = re.match(r"^```(?:json)?\s*([\s\S]*?)\s*```$", t, re.I)
    if m:
        t = m.group(1)
    try:
        return json.loads(t), None
    except json.JSONDecodeError as e:
        a, b = t.find("{"), t.rfind("}")
        if 0 <= a < b:
            try:
                return json.loads(t[a : b + 1]), None
            except json.JSONDecodeError:
                pass
        return None, f"Reply is not valid JSON: {e.msg} at position {e.pos}"


def json_schema(schema: str) -> dict:
    """The JSON Schema Pydantic generates for a model (by alias, so "from" not "from_")."""
    return MODELS[schema].model_json_schema(by_alias=True)


def _clean(node, defs):
    """Inline $refs, drop titles, and turn anyOf[X, null] into type [X, "null"] so every provider accepts it."""
    if isinstance(node, list):
        return [_clean(n, defs) for n in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        return _clean(defs[node["$ref"].split("/")[-1]], defs)
    out = {}
    for k, v in node.items():
        if k in ("title", "$defs", "default"):
            continue
        out[k] = {pk: _clean(pv, defs) for pk, pv in v.items()} if k == "properties" else _clean(v, defs)
    alts = out.get("anyOf")
    if alts and all(isinstance(a, dict) and set(a) <= {"type"} | ({"pattern", "minimum", "maximum"} & set(a)) for a in alts):
        types = [a.get("type") for a in alts]
        if all(isinstance(t, str) for t in types):
            merged = {k: v for a in alts for k, v in a.items() if k != "type"}
            out.pop("anyOf")
            out = {"type": types if len(types) > 1 else types[0], **merged, **out}
    return out


_DROP = {
    "full": set(),
    "gemini": {"pattern", "minLength", "maxLength", "$schema", "$id"},
    "claude": {"pattern", "minLength", "maxLength", "minimum", "maximum", "exclusiveMinimum", "minItems", "maxItems", "$schema", "$id"},
}


def _strip(node, drop):
    if isinstance(node, list):
        return [_strip(n, drop) for n in node]
    if not isinstance(node, dict):
        return node
    return {k: ({pk: _strip(pv, drop) for pk, pv in v.items()} if k == "properties" else _strip(v, drop)) for k, v in node.items() if k not in drop}


def json_schema_for(schema: str, target: str = "full") -> dict:
    """Clean JSON Schema for the prompt ("full") or for a provider's native JSON mode ("gemini"/"claude").
    Providers get only the keywords they support; Pydantic still enforces everything afterwards."""
    raw = json_schema(schema)
    cleaned = _clean(raw, raw.get("$defs", {}))
    return _strip(cleaned, _DROP.get(target, set()))


if __name__ == "__main__":  # quick self-check: python -m wingspan.schemas (from python/)
    good = {"is_flight_booking": True, "platform": "Yatra", "pnrs": ["M7UVQI"], "passengers": ["A"], "total_paid_inr": 5695,
            "segments": [{"flight": "IX 1369", "from": "GAU", "to": "CCU", "date": "2026-11-18", "departure_time": "21:35"}]}
    bad = {**good, "total_paid_inr": "5695", "segments": [{"flight": "IX-1369", "from": "Guwahati", "to": "CCU", "date": "2026-02-30", "departure_time": "25:70"}]}
    for name, d in (("good", good), ("bad", bad)):
        ok, errs, _ = validate_reply("booking", d)
        print(name, "valid" if ok else "INVALID")
        for e in errs:
            print("  -", e)
