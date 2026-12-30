"""Run the agent from the terminal and watch it think.

    python python/run_agent.py "What is my total spend, and how much CO2 did my IndiGo flights cause?"
    python python/run_agent.py --provider gemini_lite "..."
    python python/run_agent.py --bookings my_bookings.json "..."     # your own bookings (same shape as QA_BOOKINGS)

By default it uses the synthetic demo bookings. Every run is saved to agent_logs/ (the LLM log for the repo).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wingspan.agent import run_agent, save_log  # noqa: E402
from wingspan.config import load_env  # noqa: E402
from wingspan.tasks import QA_BOOKINGS  # noqa: E402


def show(ev: str, d: dict) -> None:
    if ev == "start":
        print(f"\nQUESTION: {d['question']}\nMODEL: {d['model']}\n")
    elif ev == "step_start":
        print(f"--- step {d['step']}: sending {d['messages_sent']} message(s) to the LLM ---", flush=True)
    elif ev == "attempt" and d["attempt"] > 1:
        print("   (reply failed validation; retrying once with the error message)")
    elif ev == "step":
        print(f"THOUGHT: {d['thought']}")
        if d.get("tool_name"):
            print(f"ACTION : call {d['tool_name']}({json.dumps(d['tool_args'], ensure_ascii=False)})")
        else:
            print(f"ACTION : final answer\n\nANSWER : {d['final_answer']}")
    elif ev == "tool_result":
        text = json.dumps(d["result"], ensure_ascii=False)
        print(f"RESULT : {'ok' if d['ok'] else 'ERROR'} ({d['tool_ms']} ms) {text[:400]}{'...' if len(text) > 400 else ''}\n")
    elif ev == "meter" and d["model_sees"] is not None:
        online = "" if d["server_online"] else "  (tool server offline: only the local tools exist)"
        print(f"METER  : the model sees {d['model_sees']} tools, the catalog has {d['catalog']}  [role: {d['role']}]{online}")
    elif ev == "permission":
        label = {"refused": "REFUSED by the tool server (caller is read-only)", "approved": "APPROVED by you: repeating the call as editor",
                 "denied": "NOT approved: nothing was changed"}[d["status"]]
        print(f"PERMISSION: {d['tool_name']}({json.dumps(d['tool_args'], ensure_ascii=False)}) {label}")
    elif ev == "guardrail":
        print(f"GUARDRAIL: blocked ({d['message']}). Thrown away: {d['answer_thrown_away'][:120]}\n")
    elif ev == "error":
        print(f"ERROR  : {d['message']}")
    elif ev == "done":
        t = d["totals"]
        print(f"\nDONE: {t['calls']} LLM calls, {t['input']} tokens in / {t['output']} out, ${t['cost_usd']}, {d['wall_ms'] / 1000:.1f}s")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("question", nargs="+")
    ap.add_argument("--provider", default=None, help="gemini, gemini_lite or claude (default: gemini_lite, or AGENT_PROVIDER in .env)")
    ap.add_argument("--bookings", default=None, help="a JSON file of bookings (default: the synthetic demo bookings)")
    ap.add_argument("--role", default=None, choices=["read_only", "editor"], help="who the agent is on the tool server (default: AGENT_ROLE in .env, else read_only)")
    ap.add_argument("--approve", default="ask", choices=["ask", "yes", "no"],
                    help="when the tool server refuses a data-changing tool for a read-only agent: ask you (default), always approve, or never approve")
    ap.add_argument("--no-log", action="store_true")
    a = ap.parse_args()
    question = " ".join(a.question)
    bookings = json.loads(Path(a.bookings).read_text()) if a.bookings else QA_BOOKINGS

    def approver(tool: str, args: dict) -> bool:
        if a.approve != "ask":
            return a.approve == "yes"
        return input(f"\n>>> Approve {tool}({json.dumps(args, ensure_ascii=False)})? Type y to approve: ").strip().lower() in ("y", "yes")

    run = run_agent(load_env(), question, bookings, a.provider, emit=show, role=a.role, approver=approver)
    if not a.no_log:
        print(f"Log saved: {save_log(run)}")
    sys.exit(0 if run["ok"] else 1)


if __name__ == "__main__":
    main()
