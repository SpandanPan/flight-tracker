"""Deferred tool loading: the server ADVERTISES only two tools, and the model finds the rest by searching.

Without this, every one of the ~120 tools (name, description, argument schema) is sent to the model on every call.
With it, the model sees `search_tools` and `call_tool`. It asks "which tool does X?", gets back the 3 best matches
with their full schemas, and calls one. The other ~115 never enter the context.

Two ways to rank the tools for a query:
    bm25  (default)  a classic keyword ranking, no LLM, instant, free
    llm   (optional) a cheap LLM reads a compact list of every tool (name + one line, no schemas) and picks the best few.
                     Better at vocabulary mismatches ("forecast" vs "weather"). Costs one small LLM call per search.
                     If the LLM fails or answers nonsense, we fall back to bm25, so search never breaks.
"""
import json
import re
import sys
from typing import Awaitable, Callable, Optional, Sequence

import httpx
from fastmcp.server.transforms.search import BM25SearchTransform
from fastmcp.tools.base import Tool

from config import setting

Ask = Callable[[str], Awaitable[str]]


def one_line(tool: Tool, width: int = 110) -> str:
    first = (tool.description or "").strip().split("\n")[0]
    first = first.split(". ")[0].rstrip(".")
    return f"{tool.name}: {first[:width]}"


def compact_index(tools: Sequence[Tool]) -> str:
    """The cheap view of the catalog the LLM reads: one short line per tool, no argument schemas."""
    return "\n".join(one_line(t) for t in tools)


def build_prompt(query: str, tools: Sequence[Tool], k: int) -> str:
    return (
        "You choose tools for an AI agent. Below is the list of available tools, one per line as 'name: what it does'.\n"
        f"The agent is looking for tools for this need: {query!r}\n"
        f"Reply with the names of the {k} most useful tools for that need, best first, separated by commas. "
        "Use only names from the list. Reply with nothing else.\n\n" + compact_index(tools)
    )


def parse_names(reply: str, known: Sequence[str]) -> list:
    """Keep only names that really exist, in the order the LLM gave them, without repeats."""
    names = []
    for word in re.findall(r"[A-Za-z0-9_]+", reply or ""):
        if word in known and word not in names:
            names.append(word)
    return names


async def gemini_ask(prompt: str) -> str:
    """Ask a cheap Gemini model (plain text in, plain text out; no JSON mode, so nothing to break when the API changes)."""
    key = setting("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set")
    model = setting("TOOL_SEARCH_MODEL", "gemini-3.1-flash-lite")
    url = f"{setting('GEMINI_BASE_URL', 'https://generativelanguage.googleapis.com')}/v1beta/models/{model}:generateContent"
    async with httpx.AsyncClient(timeout=20.0) as client:
        for thinking in (True, False):  # some models reject the thinking setting: retry without it
            config = {"temperature": 0, "maxOutputTokens": 256}
            if thinking:
                config["thinkingConfig"] = {"thinkingLevel": "minimal"}
            body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": config}
            response = await client.post(url, headers={"x-goog-api-key": key}, json=body)
            if response.status_code == 400 and thinking:
                continue
            response.raise_for_status()
            parts = (response.json().get("candidates") or [{}])[0].get("content", {}).get("parts", [])
            return "".join(p.get("text", "") for p in parts if not p.get("thought"))
    raise RuntimeError("Gemini rejected the request")


class WingspanSearch(BM25SearchTransform):
    """FastMCP's BM25 search transform, plus (a) an optional LLM ranker and (b) a record of the full catalog for the meter."""

    def __init__(self, *, max_results: int = 3, hide: bool = True, ask: Optional[Ask] = None, **kwargs):
        super().__init__(max_results=max_results, **kwargs)
        self.final_count = max_results
        self.hide = hide          # False = advertise every tool (used to compare token counts)
        self.ask = ask            # None = bm25 only
        self.catalog: list = []   # every tool, as last seen by transform_tools

    async def transform_tools(self, tools):
        self.catalog = list(tools)
        return await super().transform_tools(tools) if self.hide else tools

    async def _search(self, tools, query):
        ranked = list(await super()._search(tools, query))
        if self.ask is None:
            return ranked[: self.final_count]
        try:
            reply = await self.ask(build_prompt(query, tools, self.final_count))
            by_name = {t.name: t for t in tools}
            picked = [by_name[n] for n in parse_names(reply, list(by_name))]
            if picked:
                return picked[: self.final_count]
            print("tool search: the LLM named no known tool, using bm25", file=sys.stderr)
        except Exception as e:  # any failure: keep working with the keyword ranking
            print(f"tool search: LLM ranking failed ({type(e).__name__}: {e}), using bm25", file=sys.stderr)
        return ranked[: self.final_count]


def tokens_estimate(tools) -> int:
    """About 4 characters per token: close enough to compare 'all tools' with 'two tools'."""
    rows = []
    for t in tools:  # server-side Tool objects and client-side mcp Tool objects both work
        rows.append(t.to_mcp_tool().model_dump(mode="json", by_alias=True, exclude_none=True) if hasattr(t, "to_mcp_tool")
                    else t.model_dump(mode="json", by_alias=True, exclude_none=True))
    return len(json.dumps(rows)) // 4
