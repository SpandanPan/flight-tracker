"""Shared test setup. No LLM and no internet: a real server runs on localhost, the weather call is faked."""
import socket
import threading
import time

import pytest
import uvicorn
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

import server


@pytest.fixture(autouse=True)
def trips_file(tmp_path, monkeypatch):
    """Every test gets its own empty trips.json."""
    path = tmp_path / "trips.json"
    monkeypatch.setenv("WINGSPAN_TRIPS_FILE", str(path))
    return path


@pytest.fixture(scope="session")
def server_url():
    """Start the real MCP server over HTTP (the same way the agent will reach it)."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    uv = uvicorn.Server(uvicorn.Config(server.mcp.http_app(), host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=uv.run, daemon=True)
    thread.start()
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), 0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    yield f"http://127.0.0.1:{port}/mcp"
    uv.should_exit = True


@pytest.fixture(autouse=True)
def no_tokens(monkeypatch):
    """Dev mode by default, whatever the developer has in .env. test_auth.py turns tokens on."""
    import policy
    monkeypatch.setattr(policy, "tokens", lambda: {"read_only": "", "editor": ""})


@pytest.fixture
def connect(server_url):
    """connect(role) -> a client whose every request carries that role (None = no role header at all)."""
    def make(role=None, token=None):
        headers = {"X-Wingspan-Role": role} if role else {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return Client(StreamableHttpTransport(server_url, headers=headers))
    return make


@pytest.fixture
def fake_weather(monkeypatch):
    """Replace the network call with a canned Open-Meteo answer (16 days from 2026-12-27)."""
    import weather
    from datetime import date, timedelta
    start = date(2026, 12, 27)
    days = [(start + timedelta(days=i)).isoformat() for i in range(16)]
    fake = {"daily": {
        "time": days,
        "weather_code": [2] * 16,
        "temperature_2m_max": [26.4] * 16,
        "temperature_2m_min": [14.6] * 16,
        "precipitation_probability_max": [10] * 16,
    }}
    calls = []
    monkeypatch.setattr(weather, "fetch_json", lambda url, params: calls.append(params) or fake)
    return calls
