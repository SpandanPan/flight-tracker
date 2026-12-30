"""Settings and secrets from the extension's .env file (one level above python/)."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[2]  # the flight-tracker folder
ENV_FILE = ROOT / ".env"

DEFAULTS = {
    "DEFAULT_PROVIDER": "gemini",
    "GEMINI_MODEL": "gemini-3.5-flash",
    "GEMINI_LITE_MODEL": "gemini-3.1-flash-lite",  # second Gemini model (same GEMINI_API_KEY; free tier)
    "CLAUDE_MODEL": "claude-haiku-5-5",
    "ANTHROPIC_VERSION": "2026-10-21",
    "STRUCTURED_MODE": "native",          # native = provider JSON-schema mode; prompt = schema in the prompt only
    "LLM_TEMPERATURE": "0",
    "LLM_MAX_TOKENS": "4096",
    "GEMINI_THINKING_LEVEL": "minimal",   # Gemini Flash thinks before writing; minimal keeps first-token latency low
    "GEMINI_BASE_URL": "https://generativelanguage.googleapis.com",
    "ANTHROPIC_BASE_URL": "https://api.anthropic.com",
    "WINGSPAN_HOST": "127.0.0.1",
    "WINGSPAN_PORT": "8787",
    "MCP_URL": "http://127.0.0.1:8000/mcp",   # the tool server (python mcp_server/server.py)
    "AGENT_ROLE": "read_only",                # read_only: the tool server refuses data-changing tools. editor: allowed
}

# USD per 1M tokens (standard text), checked 2026-12-18 on the providers' pricing pages.
# Override in .env: PRICE_<model>=<input>,<output>
PRICES_CHECKED = "2026-12-18"
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-haiku-4-5": (1.00, 5.00),
    "gemini-3.5-flash": (1.50, 9.00),
    "gemini-3-flash-preview": (0.50, 3.00),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
}


def load_env() -> dict:
    env = dict(DEFAULTS)
    if ENV_FILE.exists():
        for raw in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            m = re.match(r"^(?:export\s+)?([A-Za-z_][\w.\-]*)\s*=\s*(.*)$", line)
            if not m or line.startswith("#"):
                continue
            v = m.group(2).strip()
            v = v[1:-1] if len(v) > 1 and v[0] == v[-1] and v[0] in "'\"" else re.sub(r"\s+#.*$", "", v)
            if v:
                env[m.group(1)] = v
    env.update({k: v for k, v in os.environ.items() if re.match(r"^(GEMINI|ANTHROPIC|CLAUDE|PRICE_|STRUCTURED|LLM_|WINGSPAN_|DEFAULT_PROVIDER|AGENT_|MCP_|SMTP_|EMAIL_)", k) and v})
    return env


# provider id -> (API kind, model setting). gemini and gemini_lite share GEMINI_API_KEY.
PROVIDERS = {
    "gemini": ("gemini", "GEMINI_MODEL"),
    "gemini_lite": ("gemini", "GEMINI_LITE_MODEL"),
    "claude": ("claude", "CLAUDE_MODEL"),
}
ALIASES = {"anthropic": "claude", "haiku": "claude", "flash": "gemini", "lite": "gemini_lite", "flash_lite": "gemini_lite", "gemini-lite": "gemini_lite"}


def provider_config(env: dict, provider: Optional[str] = None) -> dict:
    p = (provider or env.get("DEFAULT_PROVIDER") or "gemini").lower()
    p = ALIASES.get(p, p)
    if p not in PROVIDERS:
        p = "gemini"
    kind, model_key = PROVIDERS[p]
    claude = kind == "claude"
    return {
        "provider": p, "kind": kind,
        "model": env[model_key],
        "api_key": env.get("ANTHROPIC_API_KEY" if claude else "GEMINI_API_KEY"),
        "anthropic_version": env["ANTHROPIC_VERSION"],
        "structured": env.get("STRUCTURED_MODE", "native") != "prompt",
        "temperature": float(env["LLM_TEMPERATURE"]),
        "max_tokens": int(env["LLM_MAX_TOKENS"]),
        "thinking": "" if claude else env.get("GEMINI_THINKING_LEVEL", ""),
        "base_url": (env["ANTHROPIC_BASE_URL"] if claude else env["GEMINI_BASE_URL"]).rstrip("/"),
    }


def price_for(model: str, env: Optional[dict] = None) -> Optional[tuple]:
    o = (env or {}).get(f"PRICE_{model}")
    if o:
        try:
            i, out = (float(x) for x in o.split(","))
            return (i, out)
        except ValueError:
            pass
    return PRICES.get(model)


def cost_usd(model: str, usage: dict, env: Optional[dict] = None) -> Optional[float]:
    p = price_for(model, env)
    if not p:
        return None
    return (usage.get("input", 0) * p[0] + usage.get("output", 0) * p[1]) / 1e6
