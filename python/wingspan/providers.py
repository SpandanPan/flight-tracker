"""Streaming clients for Gemini Flash and Claude Haiku: urllib + Server-Sent Events, no SDKs.

stream_chat(cfg, system, messages, schema_name, on_text, on_request, should_stop) -> dict
    text, ttft_ms, total_ms, usage {input, output}, truncated, stop_reason, mode, thought_tokens
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from typing import Callable, Optional

from .schemas import json_schema_for


class ProviderError(Exception):
    def __init__(self, status: int, msg: str, provider: str):
        super().__init__(f"{provider} {status}: {msg}")
        self.status, self.msg = status, msg


class Stopped(Exception):
    """Raised when the caller asked to stop (e.g. the browser closed the stream)."""


def _post(url: str, headers: dict, body: dict, provider: str):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"content-type": "application/json", **headers}, method="POST")
    try:
        return urllib.request.urlopen(req, timeout=180)
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", "replace")
        try:
            txt = json.loads(txt).get("error", {}).get("message", txt)
        except Exception:
            pass
        raise ProviderError(e.code, str(txt)[:400], provider) from None
    except urllib.error.URLError as e:
        raise ProviderError(0, f"network error: {e.reason}", provider) from None


def _sse(resp):
    data = []
    for raw in resp:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if line.startswith("data:"):
            data.append(line[5:].lstrip())
        elif line == "" and data:
            payload, data = "".join(data), []
            if payload != "[DONE]":
                yield payload
    if data:
        yield "".join(data)


_shape_cache: dict = {}
# Gemini reports a rejected JSON-mode field in camelCase or snake_case, e.g.
# "Invalid value at 'generation_config.response_format.text.mime_type'" or "Unknown name \"responseJsonSchema\"".
# 400s that mean "your key/project is wrong", not "this request format isn't supported": never retry those.
_AUTH_ERR = re.compile(r"API key|api_key|permission|PERMISSION_DENIED|billing|quota|not found for API version|is not found", re.I)

# Gemini JSON-mode request shapes, newest first. The current API wants responseFormat.text.mimeType as an
# ENUM ("APPLICATION_JSON"); older APIs used responseMimeType ("application/json") + responseJsonSchema.
GEMINI_SHAPES = ["responseFormat", "responseJsonSchema", "responseSchema", "mimeOnly"]
_no_thinking: set = set()


def _redact(headers: dict) -> dict:
    return {k: ("••••" if k.lower() in ("x-api-key", "x-goog-api-key", "authorization") else v) for k, v in headers.items()}


def stream_gemini(cfg, system, messages, schema_name, on_text, on_request, should_stop):
    url = f"{cfg['base_url']}/v1beta/models/{cfg['model']}:streamGenerateContent?alt=sse"
    contents = [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]} for m in messages]
    p_schema = json_schema_for(schema_name, "gemini") if schema_name else None
    # Gemini has renamed its JSON-mode fields over time: try the current shape first, then older ones,
    # and remember the one that works for this model. Pydantic validates the reply whichever shape is used.
    shapes = ["prompt"] if not (cfg["structured"] and p_schema) else [s for s in dict.fromkeys([_shape_cache.get(cfg["model"]), *GEMINI_SHAPES]) if s]
    last = None
    for shape in shapes:
        for use_thinking in dict.fromkeys([bool(cfg.get("thinking")) and cfg["model"] not in _no_thinking, False]):
            gen = {"temperature": cfg["temperature"], "maxOutputTokens": cfg["max_tokens"]}
            if shape == "responseFormat":
                gen["responseFormat"] = {"text": {"mimeType": "APPLICATION_JSON", "schema": p_schema}}
            elif shape == "responseJsonSchema":
                gen.update(responseMimeType="application/json", responseJsonSchema=p_schema)
            elif shape == "responseSchema":
                gen.update(responseMimeType="application/json", responseSchema=p_schema)
            elif shape == "mimeOnly":
                gen["responseMimeType"] = "application/json"
            if use_thinking:
                gen["thinkingConfig"] = {"thinkingLevel": cfg["thinking"]}
            body = {"contents": contents, "generationConfig": gen, "systemInstruction": {"parts": [{"text": system}]}}
            headers = {"x-goog-api-key": cfg["api_key"]}
            on_request({"provider": cfg["provider"], "model": cfg["model"], "url": url, "shape": shape, "headers": _redact({"content-type": "application/json", **headers}), "body": body})
            t0 = time.perf_counter()
            try:
                resp = _post(url, headers, body, "Gemini")
            except ProviderError as e:
                last = e
                if e.status == 400 and use_thinking and "thinking" in e.msg.lower():
                    _no_thinking.add(cfg["model"])
                    continue
                # Any other 400 on a JSON-mode shape means this model/API version doesn't accept that shape:
                # try the next one (a bad key, permissions or quota are reported straight away instead).
                if e.status == 400 and shape != "prompt" and not _AUTH_ERR.search(e.msg):
                    break
                raise
            _shape_cache[cfg["model"]] = shape
            text, ttft, usage, stop, thoughts = "", None, {"input": 0, "output": 0}, None, 0
            with resp:
                for payload in _sse(resp):
                    if should_stop():
                        raise Stopped()
                    j = json.loads(payload)
                    if "error" in j:
                        raise ProviderError(500, j["error"].get("message", payload), "Gemini")
                    cand = (j.get("candidates") or [{}])[0]
                    stop = cand.get("finishReason") or stop
                    for part in (cand.get("content") or {}).get("parts", []):
                        if part.get("thought") or not part.get("text"):
                            continue
                        if ttft is None:
                            ttft = (time.perf_counter() - t0) * 1000
                        text += part["text"]
                        on_text(part["text"], text)
                    u = j.get("usageMetadata")
                    if u:
                        thoughts = u.get("thoughtsTokenCount", 0)
                        usage = {"input": u.get("promptTokenCount", 0), "output": u.get("candidatesTokenCount", 0) + thoughts}
            return {"text": text, "ttft_ms": ttft, "total_ms": (time.perf_counter() - t0) * 1000, "usage": usage, "stop_reason": stop,
                    "truncated": stop == "MAX_TOKENS", "mode": shape, "thought_tokens": thoughts}
    raise last


def stream_claude(cfg, system, messages, schema_name, on_text, on_request, should_stop):
    url = f"{cfg['base_url']}/v1/messages"
    p_schema = json_schema_for(schema_name, "claude") if schema_name else None
    shapes = ["prompt"] if not (cfg["structured"] and p_schema) else [s for s in dict.fromkeys([_shape_cache.get(cfg["model"]), "output_config", "prompt"]) if s]
    last = None
    for shape in shapes:
        body = {"model": cfg["model"], "max_tokens": cfg["max_tokens"], "stream": True, "system": system, "temperature": cfg["temperature"], "messages": messages}
        if shape == "output_config":
            body["output_config"] = {"format": {"type": "json_schema", "schema": p_schema}}
        headers = {"x-api-key": cfg["api_key"], "anthropic-version": cfg["anthropic_version"]}
        on_request({"provider": "claude", "model": cfg["model"], "url": url, "shape": shape, "headers": _redact({"content-type": "application/json", **headers}), "body": body})
        t0 = time.perf_counter()
        try:
            resp = _post(url, headers, body, "Claude")
        except ProviderError as e:
            last = e
            if e.status == 400 and shape == "output_config" and re.search(r"output_config|format|schema", e.msg):
                continue
            raise
        _shape_cache[cfg["model"]] = shape
        text, ttft, usage, stop = "", None, {"input": 0, "output": 0}, None
        with resp:
            for payload in _sse(resp):
                if should_stop():
                    raise Stopped()
                j = json.loads(payload)
                t = j.get("type")
                if t == "error":
                    raise ProviderError(500, j.get("error", {}).get("message", payload), "Claude")
                if t == "message_start":
                    u = j["message"].get("usage", {})
                    usage["input"] = u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
                elif t == "content_block_delta" and j.get("delta", {}).get("type") == "text_delta":
                    if ttft is None:
                        ttft = (time.perf_counter() - t0) * 1000
                    text += j["delta"]["text"]
                    on_text(j["delta"]["text"], text)
                elif t == "message_delta":
                    usage["output"] = j.get("usage", {}).get("output_tokens", usage["output"])
                    stop = j.get("delta", {}).get("stop_reason") or stop
        return {"text": text, "ttft_ms": ttft, "total_ms": (time.perf_counter() - t0) * 1000, "usage": usage, "stop_reason": stop,
                "truncated": stop == "max_tokens", "mode": shape, "thought_tokens": 0}
    raise last


def stream_chat(cfg: dict, system: str, messages: list, schema_name: Optional[str],
                on_text: Callable[[str, str], None] = lambda d, f: None,
                on_request: Callable[[dict], None] = lambda r: None,
                should_stop: Callable[[], bool] = lambda: False) -> dict:
    if not cfg.get("api_key"):
        key = "ANTHROPIC_API_KEY" if cfg.get("kind", cfg["provider"]) == "claude" else "GEMINI_API_KEY"
        raise ProviderError(0, f"No API key: add {key} to the .env file (no restart needed)", cfg["provider"])
    fn = stream_claude if cfg.get("kind", cfg["provider"]) == "claude" else stream_gemini
    for attempt in range(2):  # one gentle retry on rate limits / overload (separate from the validation retry)
        try:
            return fn(cfg, system, messages, schema_name, on_text, on_request, should_stop)
        except ProviderError as e:
            if attempt == 0 and e.status in (429, 503, 529):
                time.sleep(2.5)
                continue
            raise
