"""Results tables: the short table (success, valid-JSON rate, latency, cost) and the full one, as Markdown and CSV.

A row is one task (or one live call):
    model, provider, task, kind, pass, ok, json_first_try, valid_first_try, retried, ttft_ms, latency_ms, usage, cost_usd, fails
"""
from __future__ import annotations

import csv
import io
import math
from typing import Optional

from .config import PRICES_CHECKED, price_for


def fmt_ms(v: Optional[float]) -> str:
    return "–" if v is None else (f"{v / 1000:.2f} s" if v >= 1000 else f"{round(v)} ms")


def fmt_usd(v: Optional[float]) -> str:
    return "n/a" if v is None else (f"${v:.5f}" if v < 0.01 else f"${v:.4f}")


def pct(n: int, d: int) -> str:
    return f"{round(100 * n / d)}%" if d else "–"


def summarize(rows: list) -> list:
    out = []
    for key in dict.fromkeys((r["provider"], r["model"]) for r in rows):
        rs = [r for r in rows if (r["provider"], r["model"]) == key]
        lat = sorted(r["latency_ms"] or 0 for r in rs)
        ttfts = [r["ttft_ms"] for r in rs if r.get("ttft_ms") is not None]
        costs = [r.get("cost_usd") for r in rs]
        n = len(rs)
        s = {
            "provider": key[0], "model": key[1], "n": n,
            "success": sum(bool(r["pass"]) for r in rs),
            "json_first": sum(bool(r["json_first_try"]) for r in rs),
            "valid_first": sum(bool(r["valid_first_try"]) for r in rs),
            "valid_final": sum(bool(r["ok"]) for r in rs),
            "retries": sum(bool(r["retried"]) for r in rs),
            "extract": [sum(bool(r["pass"]) for r in rs if r["kind"] == "extract"), sum(r["kind"] == "extract" for r in rs)],
            "ask": [sum(bool(r["pass"]) for r in rs if r["kind"] == "ask"), sum(r["kind"] == "ask" for r in rs)],
            "ttft_avg": sum(ttfts) / len(ttfts) if ttfts else None,
            "lat_avg": sum(lat) / n if n else None,
            "lat_p95": lat[min(n - 1, math.ceil(0.95 * n) - 1)] if n else None,
            "tok_in": sum(r["usage"]["input"] for r in rs), "tok_out": sum(r["usage"]["output"] for r in rs),
            "cost": None if any(c is None for c in costs) else sum(costs),
        }
        # pre-formatted cells for the short table (the extension shows these as-is)
        s["short"] = {
            "success": f"{s['success']}/{n} ({pct(s['success'], n)})",
            "valid_json": f"{pct(s['valid_first'], n)} → {pct(s['valid_final'], n)}",
            "latency": f"{fmt_ms(s['lat_avg'])} (first token {fmt_ms(s['ttft_avg'])})",
            "cost": f"{fmt_usd(s['cost'])} ({fmt_usd(None if s['cost'] is None else s['cost'] / n)} each)",
        }
        out.append(s)
    return out


def short_markdown(rows: list, count_label: str = "Tasks") -> str:
    S = summarize(rows)
    if not S:
        return ""
    lines = [f"| Model | {count_label} | Success | Valid JSON (1st try → after retry) | Avg latency | Cost |", "|---|---|---|---|---|---|"]
    lines += [f"| {s['model']} | {s['n']} | {s['short']['success']} | {s['short']['valid_json']} | {s['short']['latency']} | {s['short']['cost']} |" for s in S]
    return "\n".join(lines) + "\n"


def price_lines(models: list, env: Optional[dict] = None) -> list:
    out = []
    for m in models:
        p = price_for(m, env)
        out.append(f"{m} ${p[0]} in / ${p[1]} out" if p else f"{m} (no price on file)")
    return out


def markdown(rows: list, meta: dict) -> str:
    S = summarize(rows)
    L = ["# Wingspan LLM benchmark", "",
         f"Run: {meta.get('when')} · {S[0]['n'] if S else 0} tasks per model · structured mode: {meta.get('mode')} · "
         f"validator: {meta.get('validator')} · temperature {meta.get('temperature')}", "",
         "## Short table", "", short_markdown(rows),
         "## Full table", "",
         "| Model | Success | Valid JSON (1st try) | Schema-valid (1st try) | Schema-valid (after 1 retry) | Retries used | Extraction | Q&A | Avg first token | Avg latency | p95 latency | Tokens in / out | Total cost | Cost / task |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in S:
        L.append(f"| {s['model']} | {s['short']['success']} | {pct(s['json_first'], s['n'])} | {pct(s['valid_first'], s['n'])} | {pct(s['valid_final'], s['n'])} | "
                 f"{s['retries']} | {s['extract'][0]}/{s['extract'][1]} | {s['ask'][0]}/{s['ask'][1]} | {fmt_ms(s['ttft_avg'])} | {fmt_ms(s['lat_avg'])} | {fmt_ms(s['lat_p95'])} | "
                 f"{s['tok_in']:,} / {s['tok_out']:,} | {fmt_usd(s['cost'])} | {fmt_usd(None if s['cost'] is None else s['cost'] / s['n'])} |")
    L += ["", "Success = Pydantic-valid output **and** correct content (extraction: same PNRs, flights, route, date and paid amount as the gold "
          "answer; questions: the headline value matches). Latency includes the retry when one was needed. Pydantic also enforces semantic "
          "rules (real dates, origin ≠ destination, a non-flight email has no flights or price, INR/km answers are numbers).",
          f"Cost uses list prices per 1M tokens (USD), checked {PRICES_CHECKED}: {'; '.join(meta.get('price_lines', []))}.", "",
          "## Per task", "", "| Task | " + " | ".join(s["model"] for s in S) + " |", "|---|" + "---|" * len(S)]
    for tid in dict.fromkeys(r["task"] for r in rows):
        cells = []
        for s in S:
            r = next((x for x in rows if x["task"] == tid and x["model"] == s["model"]), None)
            if not r:
                cells.append("–")
                continue
            mark = "✅" if r["pass"] else ("⚠️ wrong" if r["ok"] else "❌ invalid")
            why = "" if r["pass"] else " – " + "; ".join(r.get("fails") or [])[:120]
            cells.append(f"{mark}{' (retried)' if r['retried'] else ''} {fmt_ms(r['latency_ms'])}{why}")
        L.append(f"| {tid} | " + " | ".join(cells) + " |")
    return "\n".join(L) + "\n"


def to_csv(rows: list) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["model", "provider", "task", "kind", "success", "json_first_try", "schema_valid_first_try", "schema_valid_final", "retried",
                "ttft_ms", "latency_ms", "tokens_in", "tokens_out", "cost_usd", "notes"])
    for r in rows:
        w.writerow([r["model"], r["provider"], r["task"], r["kind"], r["pass"], r["json_first_try"], r["valid_first_try"], r["ok"], r["retried"],
                    "" if r.get("ttft_ms") is None else round(r["ttft_ms"]), round(r["latency_ms"] or 0), r["usage"]["input"], r["usage"]["output"],
                    "" if r.get("cost_usd") is None else r["cost_usd"], "; ".join(r.get("fails") or [])])
    return buf.getvalue()
