"""Wingspan AI server: the extension's only way to reach an LLM.

Every Gemini / Claude call, prompt, Pydantic validation and retry happens here, in Python. The extension
sends data (bookings, a question, an email) and receives a stream of events to show on screen.

    pip install -r python/requirements.txt
    python python/server.py                 # http://127.0.0.1:8787  (keys and models from .env)

Streams (POST, reply is text/event-stream; events: request, attempt, delta, done, error):
    /ai/ask       {"provider": "gemini"|"claude", "question": "...", "bookings": [...]}
    /ai/wrapped   {"provider": ..., "stats": {...}, "bookings": [...]}
    /ai/extract   {"provider": ..., "email": {"date", "from", "subject", "body"}}
    /ai/agent     {"provider": ..., "question": "...", "bookings": [...] | null (null = synthetic demo bookings)}
                  events: start, step_start, attempt, request, delta, step, tool_result, guardrail, error, done, saved
    /bench        {"providers": ["gemini", "claude"], "tasks": ["x5", "q1"], "mode": "native"|"prompt"}
                  events: task_start, request, attempt, delta, task_done, skipped, done
JSON:
    GET  /health          models, which keys are set, Pydantic version
    GET  /tasks           the baseline task list
    GET  /calls           log of live AI calls + the short table;  DELETE /calls clears it
    POST /validate        {"schema": "booking"|"answer"|"wrapped", "data": {...}} -> {"valid", "errors"}
    GET  /schema/<name>   the JSON Schema generated from the Pydantic model

Listens on 127.0.0.1 only. Standard library HTTP server + pydantic, no web framework.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pydantic  # noqa: E402

from wingspan import __version__  # noqa: E402
from wingspan import mcp_client  # noqa: E402
from wingspan.agent import run_agent, save_log  # noqa: E402
from wingspan.bench import run_bench, save_results  # noqa: E402
from wingspan.config import ROOT, load_env, price_for, provider_config  # noqa: E402
from wingspan.prompts import FEATURES, ask_user_prompt, extract_user_prompt, wrapped_user_prompt  # noqa: E402
from wingspan.report import short_markdown, summarize  # noqa: E402
from wingspan.runner import run_structured  # noqa: E402
from wingspan.schemas import MODELS, json_schema_for, validate_reply  # noqa: E402
from wingspan.tasks import QA_BOOKINGS, TASKS  # noqa: E402

DATA = Path(__file__).resolve().parent / "data"
CALL_LOG = DATA / "calls.jsonl"
MAX_BODY = 5_000_000
_log_lock = threading.Lock()


def log_call(feature: str, res: dict, label: str) -> None:
    row = {"when": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "feature": feature, "label": label[:120],
           "model": res["model"], "provider": res["provider"], "task": feature, "kind": feature,
           "pass": res["ok"], "ok": res["ok"], "json_first_try": res["json_first_try"], "valid_first_try": res["valid_first_try"],
           "retried": res["retried"], "ttft_ms": res["ttft_ms"], "latency_ms": res["latency_ms"], "usage": res["usage"],
           "cost_usd": res["cost_usd"], "fails": [] if res["ok"] else [res["error"]]}
    with _log_lock:
        DATA.mkdir(exist_ok=True)
        with CALL_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_calls() -> list:
    if not CALL_LOG.exists():
        return []
    rows = []
    for line in CALL_LOG.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return rows


# A human decision the agent is waiting for: run id -> {"event": threading.Event, "approved": bool}
_approvals: dict = {}
_approvals_lock = threading.Lock()
APPROVAL_TIMEOUT_S = 180


class Handler(BaseHTTPRequestHandler):
    server_version = f"Wingspan/{__version__}"
    protocol_version = "HTTP/1.1"

    # ---------- plumbing ----------
    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")

    def _json(self, code: int, payload) -> None:
        body = b"" if code == 204 else json.dumps(payload, ensure_ascii=False, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ValueError("request too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def _start_stream(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self._cors()
        self.end_headers()
        self.close_connection = True
        self._gone = False

    def _emit(self, event: str, data) -> None:
        """Send one Server-Sent Event; if the browser has gone away, remember it so the LLM call stops."""
        if self._gone:
            return
        try:
            self.wfile.write(f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n".encode())
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            self._gone = True

    def _mcp_health(self, env: dict) -> dict:
        stats = mcp_client.server_stats(env)
        return {"url": mcp_client.server_url(env), "online": bool(stats), "catalog": (stats or {}).get("catalog"),
                "role": env.get("AGENT_ROLE") or "read_only", "search": (stats or {}).get("search")}

    # ---------- routes ----------
    def do_OPTIONS(self) -> None:
        self._json(204, {})

    def do_GET(self) -> None:
        if self.path in ("/", "/health"):
            env = load_env()
            g, gl, c = provider_config(env, "gemini"), provider_config(env, "gemini_lite"), provider_config(env, "claude")
            return self._json(200, {
                "ok": True, "version": __version__, "pydantic": pydantic.VERSION, "env_file": (ROOT / ".env").exists(),
                "default_provider": env.get("DEFAULT_PROVIDER"), "structured_mode": env.get("STRUCTURED_MODE"),
                "providers": {
                    "gemini": {"model": g["model"], "key": bool(g["api_key"]), "thinking": g["thinking"], "price": price_for(g["model"], env), "label": "Gemini Flash"},
                    "gemini_lite": {"model": gl["model"], "key": bool(gl["api_key"]), "thinking": gl["thinking"], "price": price_for(gl["model"], env), "label": "Gemini Flash-Lite"},
                    "claude": {"model": c["model"], "key": bool(c["api_key"]), "price": price_for(c["model"], env), "label": "Claude Haiku"},
                },
                "schemas": sorted(MODELS),
                # whether the agent's send_email tool can work (never the password itself)
                "mcp": self._mcp_health(env),
                "email": {"configured": bool(env.get("SMTP_USER") and (env.get("SMTP_APP_PASSWORD") or str(env.get("EMAIL_DRY_RUN", "")).lower() in ("1", "true", "yes"))),
                          "to": env.get("EMAIL_TO") or env.get("SMTP_USER"), "dry_run": str(env.get("EMAIL_DRY_RUN", "")).lower() in ("1", "true", "yes")},
            })
        if self.path == "/tasks":
            return self._json(200, {"tasks": [{"id": t["id"], "kind": t["kind"], "schema": t["schema"], "question": t.get("question")} for t in TASKS]})
        if self.path == "/calls":
            rows = read_calls()
            return self._json(200, {"rows": rows[-200:], "summary": summarize(rows), "short_markdown": short_markdown(rows, "Calls")})
        if self.path.startswith("/schema/"):
            name = self.path.split("/", 2)[2]
            if name in MODELS:
                return self._json(200, json_schema_for(name, "full"))
        self._json(404, {"error": "not found"})

    def do_DELETE(self) -> None:
        if self.path == "/calls":
            with _log_lock:
                if CALL_LOG.exists():
                    CALL_LOG.unlink()
            return self._json(200, {"ok": True})
        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:
        try:
            req = self._body()
        except (ValueError, json.JSONDecodeError) as e:
            return self._json(400, {"error": str(e)})
        if self.path == "/validate":
            name = req.get("schema")
            if name not in MODELS:
                return self._json(400, {"error": f"unknown schema {name!r}", "schemas": sorted(MODELS)})
            ok, errors, _ = validate_reply(name, req.get("data"))
            return self._json(200, {"valid": ok, "errors": errors, "engine": "pydantic", "pydantic": pydantic.VERSION})
        if self.path == "/ai/agent/approve":
            with _approvals_lock:
                wait = _approvals.get(req.get("id"))
            if not wait:
                return self._json(404, {"error": "no such approval is waiting (it may have timed out)"})
            wait["approved"] = bool(req.get("approve"))
            wait["event"].set()
            return self._json(200, {"ok": True})
        if self.path == "/ai/agent":
            return self._agent(req)
        if self.path.startswith("/ai/"):
            return self._ai(self.path[4:], req)
        if self.path == "/bench":
            return self._bench(req)
        self._json(404, {"error": "not found"})

    def _ai(self, feature: str, req: dict) -> None:
        if feature not in FEATURES:
            return self._json(404, {"error": f"unknown feature {feature!r}"})
        env = load_env()
        cfg = provider_config(env, req.get("provider"))
        schema_name, system = FEATURES[feature]
        try:
            if feature == "ask":
                user, label = ask_user_prompt(req["bookings"], req["question"]), req["question"]
            elif feature == "wrapped":
                user, label = wrapped_user_prompt(req["stats"], req["bookings"]), f"{req['stats'].get('period')} · {req['stats'].get('flights')} flights"
            else:
                user, label = extract_user_prompt(req["email"]), req["email"].get("subject", "")
        except (KeyError, TypeError) as e:
            return self._json(400, {"error": f"missing field {e}"})
        self._start_stream()
        self._emit("start", {"feature": feature, "provider": cfg["provider"], "model": cfg["model"], "label": label})
        res = run_structured(cfg, schema_name, system, user, env,
                             on_attempt=lambda i: self._emit("attempt", {"i": i}),
                             on_request=lambda r: self._emit("request", r),
                             on_text=lambda d, f: self._emit("delta", {"d": d}),
                             should_stop=lambda: self._gone)
        if not res["stopped"]:
            log_call(feature, res, label)
        self._emit("done", res)

    def _agent(self, req: dict) -> None:
        question = (req.get("question") or "").strip()
        if not question:
            return self._json(400, {"error": "missing field 'question'"})
        env = load_env()
        bookings = req.get("bookings") or QA_BOOKINGS   # no bookings sent -> the synthetic demo data
        role = req.get("role") if req.get("role") in ("read_only", "editor") else None

        def approver(tool: str, args: dict) -> bool:
            """The tool server refused a data-changing tool. Show the browser an Approve / Deny card and wait for the human."""
            approval_id = uuid.uuid4().hex[:10]
            wait = {"event": threading.Event(), "approved": False}
            with _approvals_lock:
                _approvals[approval_id] = wait
            self._emit("approval_needed", {"id": approval_id, "tool_name": tool, "tool_args": args, "timeout_s": APPROVAL_TIMEOUT_S})
            deadline = time.time() + APPROVAL_TIMEOUT_S
            try:
                while not wait["event"].wait(0.5):
                    if self._gone or time.time() > deadline:
                        return False
                return wait["approved"]
            finally:
                with _approvals_lock:
                    _approvals.pop(approval_id, None)

        self._start_stream()
        run = run_agent(env, question, bookings, req.get("provider"), emit=self._emit, should_stop=lambda: self._gone,
                        role=role, approver=approver)
        if not self._gone and run["error"] != "stopped":
            self._emit("saved", {"log": save_log(run)})

    def _bench(self, req: dict) -> None:
        env = load_env()
        if req.get("mode") in ("native", "prompt"):
            env["STRUCTURED_MODE"] = req["mode"]
        self._start_stream()
        result = run_bench(env, req.get("providers") or ["gemini", "gemini_lite", "claude"], req.get("tasks") or None,
                           emit=self._emit, should_stop=lambda: self._gone)
        files = save_results(result) if not self._gone else []
        self._emit("done", {"summary": result["summary"], "meta": result["meta"], "markdown": result["markdown"], "csv": result["csv"],
                            "rows": [{k: v for k, v in r.items() if k not in ("attempts", "output")} for r in result["rows"]], "files": files})

    def log_message(self, fmt: str, *args) -> None:
        if self.command in ("POST", "DELETE"):
            sys.stderr.write(f"[{time.strftime('%H:%M:%S')}] {self.command} {self.path}\n")


def main() -> None:
    env = load_env()
    ap = argparse.ArgumentParser(description="Wingspan AI server")
    ap.add_argument("--host", default=env["WINGSPAN_HOST"])
    ap.add_argument("--port", type=int, default=int(env["WINGSPAN_PORT"]))
    a = ap.parse_args()
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    srv.daemon_threads = True
    g, gl, c = provider_config(env, "gemini"), provider_config(env, "gemini_lite"), provider_config(env, "claude")
    print(f"Wingspan AI server {__version__} on http://{a.host}:{a.port}  ·  pydantic {pydantic.VERSION}")
    print(f"  Code: {Path(__file__).resolve().parent}")
    print(f"  Gemini: {g['model']} + {gl['model']} ({'key ✓' if g['api_key'] else 'no key'})   Claude: {c['model']} ({'key ✓' if c['api_key'] else 'no key'})")
    if not (ROOT / ".env").exists():
        print("  No .env found: cp .env.example .env and add your keys (the server re-reads .env on every request).")
    print("Ctrl+C to stop.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
