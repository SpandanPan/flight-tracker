"""The structured-output loop every feature uses:

    1. stream the reply from Gemini or Claude (callbacks get every chunk as it arrives)
    2. parse it as JSON and validate it with Pydantic
    3. if parsing or validation fails, retry ONCE, sending the model its own reply plus the exact errors
"""
from __future__ import annotations

import json
from typing import Callable, Optional

import pydantic

from .config import cost_usd
from .providers import ProviderError, Stopped, stream_chat
from .schemas import json_schema_for, parse_reply, validate_reply

VALIDATOR = f"pydantic {pydantic.VERSION}"


def schema_instruction(schema_name: str) -> str:
    return ("Reply with ONLY one JSON object (no prose, no markdown fences) that validates against this JSON Schema:\n"
            + json.dumps(json_schema_for(schema_name, "full"), separators=(",", ":"), ensure_ascii=False))


def retry_message(errors: list, truncated: bool) -> str:
    lines = (["Your previous reply was cut off before the JSON was complete. Be more concise this time."] if truncated else [])
    lines += ["Your previous reply failed validation:"] + [f"- {e}" for e in errors[:12]]
    lines += ["Fix every error and reply again with ONLY the corrected JSON object."]
    return "\n".join(lines)


def run_structured(cfg: dict, schema_name: str, system: str, user: str, env: Optional[dict] = None,
                   on_attempt: Callable[[int], None] = lambda i: None,
                   on_request: Callable[[dict], None] = lambda r: None,
                   on_text: Callable[[str, str], None] = lambda d, f: None,
                   should_stop: Callable[[], bool] = lambda: False,
                   max_retries: int = 1, messages: Optional[list] = None) -> dict:
    full_system = f"{system}\n\n{schema_instruction(schema_name)}"
    # the agent passes its whole history in `messages`; every other feature just passes one `user` string
    messages = list(messages) if messages else [{"role": "user", "content": user}]
    attempts, data, max_tokens, stopped, call_failed = [], None, cfg["max_tokens"], False, False

    for i in range(max_retries + 1):
        on_attempt(i)
        try:
            res = stream_chat({**cfg, "max_tokens": max_tokens}, full_system, messages, schema_name, on_text, on_request, should_stop)
        except Stopped:
            stopped = True
            attempts.append({"attempt": i + 1, "valid": False, "valid_json": False, "errors": ["stopped"], "ttft_ms": None, "total_ms": 0, "usage": {"input": 0, "output": 0}})
            break
        except (ProviderError, OSError, ValueError) as e:  # API / network errors are not validation failures
            call_failed = True
            attempts.append({"attempt": i + 1, "valid": False, "valid_json": False, "errors": [str(e)], "ttft_ms": None, "total_ms": 0, "usage": {"input": 0, "output": 0}})
            break
        value, perr = parse_reply(res["text"])
        if perr:
            errors, model = [f"Reply was cut off at the {max_tokens}-token limit ({perr})" if res["truncated"] else perr], None
        else:
            _, errors, model = validate_reply(schema_name, value)
        attempts.append({"attempt": i + 1, "valid": not errors, "valid_json": perr is None, "errors": errors,
                         "ttft_ms": res["ttft_ms"], "total_ms": res["total_ms"], "usage": res["usage"], "mode": res["mode"],
                         "truncated": res["truncated"], "thought_tokens": res["thought_tokens"], "raw": res["text"]})
        if not errors:
            data = model.model_dump(by_alias=True)
            break
        if i < max_retries:
            messages += [{"role": "assistant", "content": res["text"] or "(empty reply)"},
                         {"role": "user", "content": retry_message(errors, res["truncated"])}]
            if res["truncated"]:
                max_tokens = min(max_tokens * 2, 16384)

    usage = {"input": sum(a["usage"]["input"] for a in attempts), "output": sum(a["usage"]["output"] for a in attempts)}
    ok = data is not None
    return {
        "ok": ok, "data": data, "stopped": stopped, "call_failed": call_failed,
        "error": None if ok else "; ".join(attempts[-1]["errors"]),
        "attempts": [{k: v for k, v in a.items() if k != "raw"} for a in attempts],
        "json_first_try": attempts[0]["valid_json"], "valid_first_try": attempts[0]["valid"], "retried": len(attempts) > 1,
        "ttft_ms": attempts[0]["ttft_ms"], "latency_ms": sum(a["total_ms"] or 0 for a in attempts), "usage": usage,
        "cost_usd": cost_usd(cfg["model"], usage, env), "validator": VALIDATOR,
        "thought_tokens": sum(a.get("thought_tokens", 0) for a in attempts), "truncated": any(a.get("truncated") for a in attempts),
        "provider": cfg["provider"], "model": cfg["model"],
    }
