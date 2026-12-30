"""The agent loop. Read this file top to bottom: it is the whole idea of an agent.

    messages = [ the user's question ]
    repeat (at most MAX_STEPS times):
        1. send ALL of `messages` to the LLM            -> it replies with ONE step (validated by Pydantic):
                                                           thought + (a tool call OR a final answer)
        2. add that reply to `messages`
        3. if it is the final answer: stop
        4. otherwise run the tool in Python, add the result to `messages`, and go back to 1

Because every call carries the whole history, the model can see what it already did and what the tools returned.
That growing `messages` list IS the agent's memory. No framework is involved.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from . import mcp_client
from .agent_tools import TOOLS, run_tool, tool_catalog
from .config import provider_config
from .runner import run_structured

MAX_STEPS = 14   # a trip task can need several searches: find a tool, use it, find the next one ...
LOG_DIR = Path(__file__).resolve().parent.parent.parent / "agent_logs"   # <repo>/agent_logs (committed: the assignment's LLM logs)

AGENT_SYSTEM = """You are Wingspan Agent. You answer questions about the user's own flight history by using tools.

You work in steps. On EVERY turn reply with one JSON step:
  - action "call_tool": pick exactly one tool and give its arguments. You will receive the tool's result in the next message.
  - action "final_answer": when you have everything you need, give the answer.

Rules:
1. Never guess facts about the user's flights: get them with search_flights.
2. Never do arithmetic yourself, not even adding or subtracting two numbers: use calculate. Use ONE calculate call per number you want
   to report (do not mix two different quantities in one expression). Every number in your final answer must be copied from a tool result.
3. If a tool returns an error, read it, fix the arguments and try again.
4. In "thought", say in one or two sentences what you know so far and why you take this action.
5. Definitions: a flight = one segment. Spend = the sum of net_paid_inr over the bookings, and it INCLUDES cancelled bookings
   (money lost on a cancellation still counts), so for spend questions call search_flights with include_cancelled=true.
   Flights actually flown exclude cancelled bookings (the default).
6. Every flight from search_flights already has its km. For CO2, add those km with calculate and multiply by 0.12 (kg per passenger-km).
   Use route_distance only for a route that is not in the user's flights.
7. Email: use send_email only if the user asks to be emailed. Write it AFTER you have every number from tools, call it once, then confirm in your final answer.
   If send_email returns an error about setup, do not retry: tell the user the problem in your final answer.
8. The tool server: search_tools finds tools you cannot see (trips, airport weather, unit converters, date helpers ...). To use one: call search_tools
   with a short description, read the tools it returns, then call the one you want by its exact name with the arguments it lists. You can only call
   a tool after search_tools has returned it. If a tool says "Permission denied", do not retry: tell the user in your final answer that an editor must approve.
   Search for ONE need at a time (short query such as "weather forecast" or "save a note on a trip"); a search returns only the 3 best matches.
   Never delete a trip unless the user asked to delete it; in that case pass confirm=true (their request is the confirmation; a human is also asked to approve).
   Trip tasks: trip_list shows saved trips (the next trip is the one with the earliest date from today on). Save a weather forecast on a trip with trip_update
   (add_note, using the forecast's 'summary' text exactly). Call show_trip_dashboard LAST, after the notes are saved: it shows the user a visual dashboard in the plugin.
9. Be efficient: one search_flights call with the right filters, then one calculate call, then the answer. Amounts in ₹. Keep the final answer short and plain.

Tools you can call:
""" + tool_catalog()


def _history_text(step: dict) -> str:
    """How an earlier step is written back into the conversation (the model sees its own past replies)."""
    return json.dumps({k: v for k, v in step.items() if v is not None}, ensure_ascii=False)


def _numbers(text: str) -> list:
    """Every number in a piece of text, as (value, decimals): '₹68,462' -> (68462.0, 0), '952.08 kg' -> (952.08, 2)."""
    out = []
    for m in re.findall(r"\d[\d,]*(?:\.\d+)?", text):
        m = m.replace(",", "")
        out.append((float(m), len(m.split(".")[1]) if "." in m else 0))
    return out


def unsupported_numbers(answer: str, evidence: list) -> list:
    """Numbers in the answer that no tool result (or the question) contains. Rounding is allowed: 952.08 supports '952' and '952.1'."""
    have = [v for text in evidence for v, _ in _numbers(text)]
    bad = []
    for v, d in _numbers(answer):
        if not any(round(t, d) == v for t in have):
            bad.append(v)
    return bad


def run_agent(env: dict, question: str, bookings: list, provider: Optional[str] = None,
              emit: Callable[[str, dict], None] = lambda ev, d: None,
              should_stop: Callable[[], bool] = lambda: False, max_steps: int = MAX_STEPS,
              role: Optional[str] = None, approver: Optional[Callable[[str, dict], bool]] = None) -> dict:
    """role: who the agent is on the tool server ("read_only" or "editor"; default AGENT_ROLE in .env, else read_only).
    approver: called as approver(tool_name, args) when the server REFUSES a data-changing tool for a read-only caller.
              If it returns True the call is repeated once as "editor" (the human said yes). None = never approve."""
    # the agent makes several short calls, so it defaults to the faster, cheaper Flash-Lite model (override: --provider or AGENT_PROVIDER in .env)
    cfg = provider_config(env, provider or env.get("AGENT_PROVIDER") or "gemini_lite")
    role = role or env.get("AGENT_ROLE") or "read_only"
    uis: list = []             # UIs (Prefab pages) that tools asked the plugin to show
    discovered: dict = {}      # tools the model found with search_tools: name -> its argument names
    found_by: dict = {}        # tool name -> the search query that found it (for the log)
    stats = mcp_client.server_stats(env) or {}
    local_count = len(TOOLS)

    def meter() -> dict:
        """The tool-count meter: what the model has in its prompt vs everything that exists."""
        return {"model_sees": local_count + len(discovered), "catalog": local_count - 1 + stats.get("catalog", 0), "discovered": sorted(discovered),
                "server_online": bool(stats), "tokens_advertised": stats.get("tokens_advertised"), "tokens_if_all_listed": stats.get("tokens_if_all_listed"),
                "search": stats.get("search"), "role": role}
    messages = [{"role": "user", "content": f"Question: {question}"}]
    steps, totals = [], {"input": 0, "output": 0, "cost_usd": 0.0, "latency_ms": 0, "calls": 0}
    final, error = None, None
    used_tools: set = set()
    evidence = [question]  # text a number in the final answer may legitimately come from: the question and every tool result
    t0 = time.time()
    emit("start", {"question": question, "model": cfg["model"], "provider": cfg["provider"], "max_steps": max_steps, "role": role})
    emit("meter", meter())

    for n in range(1, max_steps + 1):
        if should_stop():
            error = "stopped"
            break
        emit("step_start", {"step": n, "messages_sent": len(messages), "messages": messages})
        res = run_structured(
            cfg, "agent_step", AGENT_SYSTEM, "", env, messages=messages, should_stop=should_stop,
            on_attempt=lambda i, n=n: emit("attempt", {"step": n, "attempt": i + 1}),
            on_request=lambda r, n=n: emit("request", {"step": n, **r}),
            on_text=lambda d, f, n=n: emit("delta", {"step": n, "delta": d, "full": f}))
        totals["calls"] += 1
        totals["input"] += res["usage"]["input"]
        totals["output"] += res["usage"]["output"]
        totals["cost_usd"] += res["cost_usd"] or 0
        totals["latency_ms"] += res["latency_ms"] or 0
        if not res["ok"]:
            error = res["error"] or "the model call failed"
            emit("error", {"step": n, "message": error, "call_failed": res["call_failed"], "retried": res["retried"]})
            break

        step = res["data"]
        messages.append({"role": "assistant", "content": _history_text(step)})
        record = {"step": n, "thought": step["thought"], "action": step["action"], "messages_sent": len(messages) - 1,
                  "retried": res["retried"], "usage": res["usage"], "latency_ms": res["latency_ms"]}
        if step["action"] == "final_answer" and not used_tools:
            # GUARDRAIL: a small model may "answer" straight away with numbers it made up. We do not accept that:
            # the answer is thrown away and the model is told, in the history, to look at the real data first.
            record.update({"rejected": True, "reject_reason": "answered before calling any tool"})
            steps.append(record)
            note = ("REJECTED: you answered without looking at the real data, so those numbers are guesses. "
                    "Call a tool first (search_flights for flights, search_tools for trips or weather, calculate for arithmetic), then answer.")
            emit("guardrail", {"step": n, "message": record["reject_reason"], "answer_thrown_away": step["final_answer"],
                               "added": [{"role": "assistant", "content": messages[-1]["content"]}, {"role": "user", "content": note}]})
            messages.append({"role": "user", "content": note})
            continue
        bad = unsupported_numbers(step["final_answer"], evidence) if step["action"] == "final_answer" else []
        if bad and n < max_steps:
            # GUARDRAIL 2: a number in the answer that no tool produced was worked out in the model's head, so it may be wrong.
            shown = ", ".join(f"{b:g}" for b in bad)
            record.update({"rejected": True, "reject_reason": f"numbers not found in any tool result: {shown}"})
            steps.append(record)
            note = (f"REJECTED: these numbers in your answer did not come from any tool result: {shown}. "
                    "Get each one from the calculate tool (one expression per number), then answer using the tool's exact result.")
            emit("guardrail", {"step": n, "message": record["reject_reason"], "answer_thrown_away": step["final_answer"],
                               "added": [{"role": "assistant", "content": messages[-1]["content"]}, {"role": "user", "content": note}]})
            messages.append({"role": "user", "content": note})
            continue
        if step["action"] == "final_answer":
            record["final_answer"] = step["final_answer"]
            steps.append(record)
            emit("step", {**record, "added": [messages[-1]]})
            final = step["final_answer"]
            break

        used_tools.add(step["tool_name"])
        args = json.loads(step["tool_args_json"] or "{}")
        record.update({"tool_name": step["tool_name"], "tool_args": args})
        emit("step", {**record, "added": [messages[-1]]})
        t_tool = time.time()
        if step["tool_name"] == "send_email":
            # GUARDRAIL 3: never email a number the tools did not produce. The email is NOT sent; the model gets this as the tool result.
            bad = unsupported_numbers(f"{args.get('subject', '')} {args.get('body', '')}", evidence)
            if bad:
                shown = ", ".join(f"{b:g}" for b in bad)
                ok, result = False, {"error": f"Email NOT sent: these numbers are not in any tool result: {shown}. Get each one from the calculate tool "
                                              "(one expression per number), then write the email using the tool's exact results."}
                emit("guardrail", {"step": n, "message": f"email blocked, numbers not found in any tool result: {shown}", "answer_thrown_away": args.get("body", "")})
            else:
                ok, result = run_tool(step["tool_name"], args, bookings, env)
        elif step["tool_name"] == "search_tools":
            ok, result = mcp_client.search_tools(env, role, args.get("query"))
            record["via"] = {"proxy": "search_tools", "query": args.get("query"), "returned": []}
            if ok:
                for t in result["tools"]:
                    discovered[t["name"]] = list(t["arguments"])
                    found_by.setdefault(t["name"], args.get("query"))
                    record["via"]["returned"].append(t["name"])
                emit("meter", meter())
        elif step["tool_name"] in discovered:
            record["via"] = {"proxy": "call_tool", "name": step["tool_name"], "role": role, "found_by_query": found_by.get(step["tool_name"])}
            ok, result = mcp_client.call_server_tool(env, role, "call_tool", {"name": step["tool_name"], "arguments": args})
            if not ok and mcp_client.is_permission_denied(result):
                # The tool server refused: this caller may only read. Show that, then let a human decide.
                record["permission"] = "refused"
                emit("permission", {"step": n, "tool_name": step["tool_name"], "tool_args": args, "status": "refused", "role": role, "message": result["error"]})
                if approver is not None and approver(step["tool_name"], args):
                    record["permission"] = "approved"
                    record["via"]["role"] = "editor (approved by a human)"
                    emit("permission", {"step": n, "tool_name": step["tool_name"], "tool_args": args, "status": "approved", "role": "editor"})
                    ok, result = mcp_client.call_server_tool(env, "editor", "call_tool", {"name": step["tool_name"], "arguments": args})
                else:
                    record["permission"] = "denied"
                    emit("permission", {"step": n, "tool_name": step["tool_name"], "tool_args": args, "status": "denied", "role": role})
        elif step["tool_name"] not in TOOLS:
            ok, result = False, {"error": f"{step['tool_name']!r} is not a tool you have discovered. If it lives on the tool server, call search_tools first "
                                          f"(it returns the exact name). Your own tools are: {', '.join(TOOLS)}."}
        else:
            record["via"] = {"proxy": "local"}
            ok, result = run_tool(step["tool_name"], args, bookings, env)
        if ok and isinstance(result, dict) and result.get("ui_url") and step["tool_name"] in discovered:
            emit("ui", {"step": n, "tool_name": step["tool_name"], "url": result["ui_url"], "title": result.get("title") or "Dashboard"})
            uis.append({"url": result["ui_url"], "title": result.get("title") or "Dashboard"})
        record.update({"tool_ok": ok, "tool_result": result, "tool_ms": round((time.time() - t_tool) * 1000, 1)})
        steps.append(record)
        evidence.append(json.dumps(result, ensure_ascii=False))
        label = "Tool result" if ok else "Tool ERROR"
        messages.append({"role": "user", "content": f"{label} from {step['tool_name']}:\n{json.dumps(result, ensure_ascii=False, separators=(',', ':'))}"})
        emit("tool_result", {"step": n, "tool_name": step["tool_name"], "ok": ok, "result": result, "tool_ms": record["tool_ms"], "via": record.get("via"),
                             "added": [messages[-1]]})
    else:
        error = f"No final answer after {max_steps} steps"
        emit("error", {"step": max_steps, "message": error})

    totals["cost_usd"] = round(totals["cost_usd"], 6)
    out = {"ok": final is not None, "question": question, "final_answer": final, "error": error, "steps": steps,
           "totals": totals, "meter": meter(), "uis": uis, "wall_ms": round((time.time() - t0) * 1000), "model": cfg["model"], "provider": cfg["provider"],
           "system_prompt": AGENT_SYSTEM, "messages": messages}
    emit("done", {k: v for k, v in out.items() if k not in ("system_prompt", "messages")})
    return out


def deferred_section(run: dict) -> list:
    """The 'deferred tool calling' part of the log: the two tools the model really sees on the tool server, and what went through them."""
    searches = [s for s in run["steps"] if (s.get("via") or {}).get("proxy") == "search_tools"]
    calls = [s for s in run["steps"] if (s.get("via") or {}).get("proxy") == "call_tool"]
    m = run["meter"]
    if not searches and not calls:
        return []
    out = ["## Deferred tool calling", "",
           f"The tool server holds {m['catalog'] - (m['model_sees'] - len(m['discovered']) - 1)} tools. Instead of listing them, the model is given two doors: "
           "**`search_tools`** (describe a need, get the best 3 tools with their schemas) and **`call_tool`** (run a tool by name; the agent only allows names that a search returned).", "",
           f"- searches: {len(searches)}  |  calls through `call_tool`: {len(calls)}  |  tools the model had to read about: {len(m['discovered'])}"]
    if m.get("tokens_if_all_listed"):
        out.append(f"- context cost: about {m['tokens_if_all_listed']:,} tokens per call if every server tool were listed, versus about {m['tokens_advertised']:,} for the two doors "
                   f"(+ the schemas of the {len(m['discovered'])} tool(s) found)")
    out += [f"- tool meter at the end: the model saw {m['model_sees']} tools of {m['catalog']}  |  search ranking: {m.get('search') or 'n/a'}  |  agent role: {m['role']}", "",
            "| Step | Door | What the model asked for | What happened |", "|---|---|---|---|"]
    for s in run["steps"]:
        v = s.get("via") or {}
        if v.get("proxy") == "search_tools":
            out.append(f"| {s['step']} | `search_tools` | \"{v['query']}\" | returned {', '.join('`' + n + '`' for n in v['returned']) or 'nothing'} |")
        elif v.get("proxy") == "call_tool":
            perm = f", permission **{s['permission']}**" if s.get("permission") else ""
            out.append(f"| {s['step']} | `call_tool` | `{v['name']}({json.dumps(s['tool_args'], ensure_ascii=False)[:90]})` | {'ok' if s['tool_ok'] else 'ERROR'}{perm} |")
    out.append("")
    return out


def to_markdown(run: dict) -> str:
    """A readable log of one run: the conversation, every tool call and result. Paste-ready for the repo's LLM logs."""
    t = run["totals"]
    out = [f"# Agent run: {run['question']}", "",
           f"- model: `{run['model']}`  |  LLM calls: {t['calls']}  |  tokens in/out: {t['input']}/{t['output']}  |  "
           f"cost: ${t['cost_usd']}  |  time: {run['wall_ms'] / 1000:.1f}s",
           f"- tool meter: model saw {run['meter']['model_sees']} tools, catalog has {run['meter']['catalog']} (role: {run['meter']['role']})",
           *([f"- UI shown in the plugin (Prefab): {', '.join(u['url'] for u in run['uis'])}"] if run.get("uis") else []),
           f"- tools used: {', '.join(dict.fromkeys(s['tool_name'] for s in run['steps'] if s.get('tool_name'))) or 'none'}", ""]
    out += deferred_section(run)
    for s in run["steps"]:
        out += [f"## Step {s['step']}", f"**Thought:** {s['thought']}", ""]
        if s.get("rejected"):
            out += [f"**GUARDRAIL: answer rejected** ({s['reject_reason']}). The model was told to use the tools first.", ""]
        elif s.get("tool_name"):
            if s.get("permission"):
                out += [f"**PERMISSION:** the tool server refused this for a read-only caller; outcome: **{s['permission']}**.", ""]
            v = s.get("via") or {}
            if v.get("proxy") == "search_tools":
                out += [f"**Via the tool server's search:** `search_tools(query={v['query']!r})` returned {', '.join('`' + n + '`' for n in v['returned']) or 'nothing'}", ""]
            elif v.get("proxy") == "call_tool":
                out += [f"**Via the tool server's proxy:** `call_tool(name={v['name']!r}, arguments=...)` as role `{v['role']}`; the tool was found by searching {v['found_by_query']!r}", ""]
            elif v.get("proxy") == "local":
                out += ["**Via:** a local tool (runs inside the agent, no tool server)", ""]
            out += [f"**Tool call:** `{s['tool_name']}({json.dumps(s['tool_args'], ensure_ascii=False)})`", "",
                    f"**Tool result ({'ok' if s['tool_ok'] else 'ERROR'}):**", "```json",
                    json.dumps(s["tool_result"], ensure_ascii=False, indent=1)[:3000], "```", ""]
        else:
            out += [f"**Final answer:** {s['final_answer']}", ""]
    if run["error"]:
        out += [f"**Stopped:** {run['error']}", ""]
    out += ["## Messages sent to the LLM on the last call", "(the model sees the system prompt plus these, in order)", "```json",
            json.dumps(run["messages"], ensure_ascii=False, indent=1), "```", "",
            "<details><summary>System prompt</summary>", "", "```", run["system_prompt"], "```", "</details>", ""]
    return "\n".join(out)


def save_log(run: dict) -> str:
    """Write the run's markdown log to agent_logs/ and return its path."""
    LOG_DIR.mkdir(exist_ok=True)
    path = LOG_DIR / f"{datetime.now():%Y%m%d-%H%M%S}.md"
    path.write_text(to_markdown(run), encoding="utf-8")
    return str(path)
