"""Runs the baseline task set on one or more providers (used by the server's /bench and by run_eval.py)."""
from __future__ import annotations

import json
import time
from typing import Callable, Optional

from .config import ROOT, provider_config
from .report import markdown, price_lines, summarize, to_csv
from .runner import VALIDATOR, run_structured
from .tasks import TASKS, score

RESULTS = ROOT / "eval" / "results"


def run_bench(env: dict, providers: list, task_filter: Optional[list] = None,
              emit: Callable[[str, dict], None] = lambda ev, data: None,
              should_stop: Callable[[], bool] = lambda: False) -> dict:
    """emit(event, data) receives: task_start, request, attempt, delta, task_done, skipped. Returns {rows, meta, summary, markdown}."""
    tasks = [t for t in TASKS if not task_filter or any(t["id"] == w or t["id"].startswith(w) for w in task_filter)]
    rows, active = [], []
    for p in dict.fromkeys(providers):
        cfg = provider_config(env, p)
        if cfg["api_key"]:
            active.append(cfg)
        else:
            emit("skipped", {"provider": cfg["provider"], "model": cfg["model"], "reason": "no API key in .env"})
    total = len(tasks) * len(active)
    for cfg in active:
        for t in tasks:
            if should_stop():
                break
            emit("task_start", {"provider": cfg["provider"], "model": cfg["model"], "task": t["id"], "kind": t["kind"], "index": len(rows), "total": total})
            res = run_structured(cfg, t["schema"], t["system"], t["user"], env,
                                 on_attempt=lambda i: emit("attempt", {"i": i}),
                                 on_request=lambda r: emit("request", r),
                                 on_text=lambda d, f: emit("delta", {"d": d}),
                                 should_stop=should_stop)
            if res["stopped"]:
                break
            passed, fails = score(t, res["data"])
            row = {"model": cfg["model"], "provider": cfg["provider"], "task": t["id"], "kind": t["kind"], "pass": res["ok"] and passed, "ok": res["ok"],
                   "json_first_try": res["json_first_try"], "valid_first_try": res["valid_first_try"], "retried": res["retried"],
                   "ttft_ms": res["ttft_ms"], "latency_ms": res["latency_ms"], "usage": res["usage"], "cost_usd": res["cost_usd"],
                   "fails": fails if res["ok"] else [res["error"]], "attempts": res["attempts"], "output": res["data"]}
            rows.append(row)
            emit("task_done", {"row": {k: v for k, v in row.items() if k not in ("attempts", "output")}, "summary": summarize(rows)})
    meta = {"when": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "mode": env.get("STRUCTURED_MODE"), "temperature": env.get("LLM_TEMPERATURE"),
            "validator": VALIDATOR, "price_lines": price_lines(list(dict.fromkeys(r["model"] for r in rows)), env)}
    md = markdown(rows, meta) if rows else ""
    return {"rows": rows, "meta": meta, "summary": summarize(rows), "markdown": md, "csv": to_csv(rows) if rows else ""}


def save_results(result: dict, stem: str = "results") -> list:
    if not result["rows"]:
        return []
    RESULTS.mkdir(parents=True, exist_ok=True)
    files = [RESULTS / f"{stem}.md", RESULTS / f"{stem}.json", RESULTS / f"{stem}.csv"]
    files[0].write_text(result["markdown"], encoding="utf-8")
    files[1].write_text(json.dumps({"meta": result["meta"], "summary": result["summary"], "rows": result["rows"]}, indent=2, default=str, ensure_ascii=False), encoding="utf-8")
    files[2].write_text(result["csv"], encoding="utf-8")
    return [str(f.relative_to(ROOT)) for f in files]
