"""Wingspan baseline benchmark from the terminal (same code path as the server's /bench).

    pip install -r python/requirements.txt
    python python/run_eval.py                          # Gemini Flash, Gemini Flash-Lite, Claude: all 14 tasks
    python python/run_eval.py --providers claude --tasks x5,q1
    python python/run_eval.py --mode prompt            # schema in the prompt only (no native JSON mode)

Every reply is streamed, validated with Pydantic and retried once with the errors.
Writes eval/results/results.md (short + full table), results.json and results.csv.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wingspan.bench import run_bench, save_results  # noqa: E402
from wingspan.config import load_env  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description="Wingspan baseline benchmark (Python + Pydantic)")
    ap.add_argument("--providers", default="gemini,gemini_lite,claude", help="any of gemini, gemini_lite, claude")
    ap.add_argument("--tasks", default="", help="comma-separated task ids or prefixes, e.g. x5,q1")
    ap.add_argument("--mode", choices=["native", "prompt"])
    a = ap.parse_args()
    env = load_env()
    if a.mode:
        env["STRUCTURED_MODE"] = a.mode

    tty = sys.stdout.isatty()
    dim = (lambda s: f"\x1b[2m{s}\x1b[0m") if tty else str
    state = {"chars": 0}

    def emit(ev: str, d: dict) -> None:
        if ev == "skipped":
            print(f"Skipping {d['provider']}: {d['reason']}")
        elif ev == "task_start":
            state["chars"] = 0
            print(f"  {d['model'][:18]:<18} {d['task']:<28} ", end="", flush=True)
        elif ev == "attempt" and d["i"] > 0:
            print(" retry ", end="", flush=True)
        elif ev == "delta":
            before = state["chars"]
            state["chars"] += len(d["d"])
            if state["chars"] // 60 > before // 60:
                print(dim("·"), end="", flush=True)
        elif ev == "task_done":
            r = d["row"]
            mark = "✔ pass" if r["pass"] else ("✖ wrong" if r["ok"] else "✖ invalid")
            timing = f"{round(r['latency_ms'])} ms" + (" · retried" if r["retried"] else "")
            why = "" if r["pass"] else dim("  " + "; ".join(r["fails"] or [])[:140])
            print(f" {mark} {dim(timing)}{why}")

    providers = [p.strip() for p in a.providers.split(",") if p.strip()]
    tasks = [t.strip() for t in a.tasks.split(",") if t.strip()] or None
    result = run_bench(env, providers, tasks, emit)
    if not result["rows"]:
        print("No runs. Add GEMINI_API_KEY and/or ANTHROPIC_API_KEY to .env")
        sys.exit(1)
    files = save_results(result)
    print("\n" + result["markdown"].split("\n## Per task")[0])
    print("Saved " + ", ".join(files))


if __name__ == "__main__":
    main()
