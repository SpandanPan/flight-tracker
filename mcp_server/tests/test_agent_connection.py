"""Contract tests for the AGENT <-> MCP SERVER connection. No real LLM and no internet.

The LLM is replaced by a script of pre-written steps, so these tests check the plumbing only:
  agent loop -> mcp_client -> real MCP server over HTTP -> tool -> result back in the agent's history.
"""
import json

import pytest

from wingspan import agent as agent_module
from wingspan import mcp_client
from wingspan.config import DEFAULTS
from wingspan.agent import run_agent


@pytest.fixture
def env(server_url):
    return {**DEFAULTS, "MCP_URL": server_url, "GEMINI_API_KEY": "unused"}


def call(name, args, thought="Calling a tool."):
    return {"thought": thought, "action": "call_tool", "tool_name": name, "tool_args_json": json.dumps(args), "final_answer": None}


def final(text, thought="I have what I need."):
    return {"thought": thought, "action": "final_answer", "tool_name": None, "tool_args_json": None, "final_answer": text}


@pytest.fixture
def script(monkeypatch):
    """script([step, step, ...]) makes the agent's 'LLM' reply with these steps in order. Returns the list of messages it was sent."""
    def install(steps):
        queue, sent = list(steps), []

        def fake_llm(cfg, schema, system, user, env, messages=None, **kwargs):
            sent.append(list(messages))
            return {"ok": True, "data": queue.pop(0), "usage": {"input": 1, "output": 1}, "cost_usd": 0, "latency_ms": 1,
                    "retried": False, "call_failed": False, "error": None}
        monkeypatch.setattr(agent_module, "run_structured", fake_llm)
        return sent
    return install


def events_of(kind, log):
    return [d for k, d in log if k == kind]


# ---- the client: what the agent sends and gets ------------------------------------------------------------------

def test_search_returns_three_tools_with_names_and_arguments(env):
    ok, result = mcp_client.search_tools(env, "read_only", "weather forecast for an airport")
    assert ok and 1 <= len(result["tools"]) <= 3
    weather = next(t for t in result["tools"] if t["name"] == "weather_at_airport")
    assert "airport" in weather["arguments"] and weather["required"] == ["airport"]


def test_empty_query_tells_the_model_what_to_send(env):
    ok, result = mcp_client.search_tools(env, "read_only", "  ")
    assert not ok and "short description" in result["error"]


def test_stats_feed_the_meter(env):
    stats = mcp_client.server_stats(env)
    assert stats["advertised"] == 2 and stats["catalog"] >= 100
    assert stats["tokens_if_all_listed"] > 20 * stats["tokens_advertised"]


def test_server_down_error_says_what_to_do_next():
    ok, result = mcp_client.call_server_tool({"MCP_URL": "http://127.0.0.1:9/mcp"}, "read_only", "search_tools", {"query": "trip"})
    assert not ok
    assert "python mcp_server/server.py" in result["error"] and "local tools" in result["error"]


def test_the_role_is_sent_as_a_header_not_an_argument(env, trips_file):
    args = {"name": "trip_add", "arguments": {"destination": "CCU", "date": "2026-12-30"}}
    ok, result = mcp_client.call_server_tool(env, "read_only", "call_tool", args)
    assert not ok and mcp_client.is_permission_denied(result) and not trips_file.exists()
    ok, result = mcp_client.call_server_tool(env, "editor", "call_tool", args)
    assert ok and result["destination"] == "CCU" and trips_file.exists()


# ---- the agent loop with a scripted LLM ---------------------------------------------------------------------------

def test_agent_finds_then_calls_a_server_tool(env, script, fake_weather):
    script([call("search_tools", {"query": "weather forecast for an airport"}),
            call("weather_at_airport", {"airport": "CCU", "date": "2026-12-29"}),
            final("Kolkata on 2026-12-29: partly cloudy, 15-26 °C, rain chance 10%.")])
    log = []
    run = run_agent(env, "What is the weather at CCU on 2026-12-29?", [], emit=lambda k, d: log.append((k, d)))
    assert run["ok"], run["error"]
    assert [s["tool_name"] for s in run["steps"] if s.get("tool_name")] == ["search_tools", "weather_at_airport"]
    assert all(s["tool_ok"] for s in run["steps"] if s.get("tool_name"))
    # the meter: the model's prompt grew only by the (at most 3) tools search_tools returned, while the catalog is huge
    first, last = events_of("meter", log)[0], run["meter"]
    assert last["model_sees"] == first["model_sees"] + len(last["discovered"]) < 10 and last["catalog"] >= 100
    assert "weather_at_airport" in last["discovered"]


def test_calling_an_undiscovered_tool_is_refused_before_the_server(env, script, trips_file):
    script([call("trip_add", {"destination": "CCU", "date": "2026-12-30"}), final("Could not add it.")])
    run = run_agent(env, "Add a trip to CCU", [], role="editor")
    step = run["steps"][0]
    assert not step["tool_ok"] and "search_tools" in step["tool_result"]["error"]
    assert not trips_file.exists()


def test_answer_without_any_tool_is_rejected(env, script):
    script([final("It is sunny."), call("search_tools", {"query": "weather"}), final("I looked it up.")])
    run = run_agent(env, "Weather?", [])
    assert run["steps"][0]["rejected"] and run["ok"]


def test_read_only_agent_is_refused_and_nothing_changes(env, script, trips_file):
    script([call("search_tools", {"query": "save a new trip"}),
            call("trip_add", {"destination": "CCU", "date": "2026-12-30"}),
            final("I could not save it: an editor must approve.")])
    log = []
    run = run_agent(env, "Save a trip to CCU on 2026-12-30", [], role="read_only", emit=lambda k, d: log.append((k, d)))
    assert run["steps"][1]["permission"] == "denied" and not run["steps"][1]["tool_ok"]
    assert "Permission denied" in run["steps"][1]["tool_result"]["error"]
    assert [d["status"] for d in events_of("permission", log)] == ["refused", "denied"]
    assert not trips_file.exists()


def test_human_approval_repeats_the_call_as_editor(env, script, trips_file):
    script([call("search_tools", {"query": "save a new trip"}),
            call("trip_add", {"destination": "CCU", "date": "2026-12-30"}),
            final("Saved trip t1 to CCU on 2026-12-30.")])
    log, asked = [], []
    run = run_agent(env, "Save a trip to CCU on 2026-12-30", [], role="read_only", emit=lambda k, d: log.append((k, d)),
                    approver=lambda tool, args: asked.append((tool, args)) or True)
    assert asked == [("trip_add", {"destination": "CCU", "date": "2026-12-30"})]
    assert run["steps"][1]["permission"] == "approved" and run["steps"][1]["tool_ok"]
    assert [d["status"] for d in events_of("permission", log)] == ["refused", "approved"]
    assert json.loads(trips_file.read_text())[0]["destination"] == "CCU"


def test_an_editor_agent_needs_no_approval(env, script, trips_file):
    script([call("search_tools", {"query": "save a new trip"}),
            call("trip_add", {"destination": "BLR", "date": "2026-12-31"}),
            final("Saved trip t1 to BLR on 2026-12-31.")])
    run = run_agent(env, "Save a trip", [], role="editor")
    assert "permission" not in run["steps"][1] and run["steps"][1]["tool_ok"]


def test_a_tool_server_error_reaches_the_model_with_next_steps(env, script):
    script([call("search_tools", {"query": "weather forecast"}),
            call("weather_at_airport", {"airport": "XYZ"}),
            final("That airport is not supported.")])
    run = run_agent(env, "Weather at XYZ", [])
    error = run["steps"][1]["tool_result"]["error"]
    assert not run["steps"][1]["tool_ok"] and "BLR" in error and "not supported" in error
    # and the error is in the history the model sees on its next turn
    assert any("Tool ERROR from weather_at_airport" in m["content"] for m in run["messages"])


def test_a_tool_that_makes_a_ui_tells_the_plugin_where_to_show_it(env, script, fake_weather):
    script([call("search_tools", {"query": "show a visual dashboard of my trip"}),
            call("show_trip_dashboard", {}),
            final("Here is your dashboard.")])
    log = []
    run = run_agent(env, "Show my dashboard", [], emit=lambda k, d: log.append((k, d)))
    ui = events_of("ui", log)
    assert run["ok"] and len(ui) == 1 and ui[0]["url"].startswith("http://127.0.0.1:") and "/dashboard/" in ui[0]["url"]
    assert run["uis"][0]["url"] == ui[0]["url"]


def test_the_all_in_one_trip_task_end_to_end(env, script, fake_weather, trips_file):
    """weather (internet) -> save in trip notes (file, needs approval) -> dashboard (Prefab UI). One run, no LLM."""
    note = "2026-12-30: partly cloudy, 15-26 °C, rain chance 10%"
    mcp_client.call_server_tool(env, "editor", "call_tool", {"name": "trip_add", "arguments": {"destination": "CCU", "date": "2026-12-30"}})
    script([call("search_tools", {"query": "list my saved trips"}), call("trip_list", {}),
            call("search_tools", {"query": "weather forecast"}), call("weather_at_airport", {"airport": "CCU", "date": "2026-12-30"}),
            call("search_tools", {"query": "save a note on a trip"}), call("trip_update", {"trip_id": "t1", "add_note": note}),
            call("search_tools", {"query": "show it on a dashboard"}), call("show_trip_dashboard", {}),
            final("Saved the forecast on t1 and showed the dashboard.")])
    log = []
    run = run_agent(env, "Find the weather at CCU for my next trip, save it in my trip notes, and show it on a dashboard.", [],
                    role="read_only", emit=lambda k, d: log.append((k, d)), approver=lambda tool, args: True)
    assert run["ok"], run["error"]
    assert [d["status"] for d in events_of("permission", log)] == ["refused", "approved"]       # only the write needed approval
    assert json.loads(trips_file.read_text())[0]["notes"] == [note]
    assert len(run["uis"]) == 1


def test_the_log_shows_both_doors_of_deferred_tool_calling(env, script, trips_file):
    from wingspan.agent import to_markdown
    script([call("search_tools", {"query": "list my saved trips"}), call("trip_list", {}), final("You have no trips saved.")])
    run = run_agent(env, "What trips do I have?", [])
    assert run["steps"][0]["via"] == {"proxy": "search_tools", "query": "list my saved trips", "returned": run["steps"][0]["via"]["returned"]}
    assert "trip_list" in run["steps"][0]["via"]["returned"]
    assert run["steps"][1]["via"]["proxy"] == "call_tool" and run["steps"][1]["via"]["found_by_query"] == "list my saved trips"
    md = to_markdown(run)
    assert "## Deferred tool calling" in md and "`search_tools`" in md and "`call_tool`" in md and "tokens per call" in md
    assert "Via the tool server's proxy" in md
