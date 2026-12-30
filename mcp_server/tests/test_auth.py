"""Tokens: a view token reads, an edit token also writes, anything else is stopped. No LLM involved."""
import json
import sys

import pytest

sys.path.insert(0, "../python")
from wingspan import mcp_client
from tests.test_contract import call

VIEW, EDIT = "view-token-for-tests", "edit-token-for-tests"


@pytest.fixture(autouse=True)
def tokens_on(monkeypatch, no_tokens):
    import policy
    monkeypatch.setattr(policy, "tokens", lambda: {"read_only": VIEW, "editor": EDIT})


async def test_no_token_is_stopped_with_next_steps(connect):
    async with connect(None) as client:
        is_error, text = await call(client, "trip_list")
    assert is_error and "Authentication required" in text and "WINGSPAN_VIEW_TOKEN" in text and "Do not retry" in text


async def test_wrong_token_is_stopped(connect):
    async with connect(None, token="guess") as client:
        is_error, text = await call(client, "trip_list")
    assert is_error and "Authentication failed" in text and "guess" not in text


async def test_view_token_reads_but_cannot_write(connect, trips_file):
    async with connect(None, token=VIEW) as client:
        ok_error, listing = await call(client, "trip_list")
        bad, text = await call(client, "trip_add", {"destination": "CCU", "date": "2026-12-30"})
    assert not ok_error and json.loads(listing)["count"] == 0
    assert bad and "Permission denied" in text and not trips_file.exists()


async def test_edit_token_can_write(connect, trips_file):
    async with connect(None, token=EDIT) as client:
        is_error, text = await call(client, "trip_add", {"destination": "CCU", "date": "2026-12-30"})
    assert not is_error and trips_file.exists()


async def test_the_role_header_cannot_replace_a_token(connect, trips_file):
    """With tokens on, claiming to be an editor in a header gets you nothing."""
    async with connect("editor", token=VIEW) as client:
        is_error, text = await call(client, "trip_add", {"destination": "CCU", "date": "2026-12-30"})
    assert is_error and "Permission denied" in text and not trips_file.exists()


def test_the_agent_sends_the_view_token_first_and_the_edit_token_after_approval(server_url, trips_file):
    env = {"MCP_URL": server_url, "WINGSPAN_VIEW_TOKEN": VIEW, "WINGSPAN_EDIT_TOKEN": EDIT}
    args = {"name": "trip_add", "arguments": {"destination": "CCU", "date": "2026-12-30"}}
    ok, result = mcp_client.call_server_tool(env, "read_only", "call_tool", args)
    assert not ok and mcp_client.is_permission_denied(result) and not trips_file.exists()
    ok, result = mcp_client.call_server_tool(env, "editor", "call_tool", args)
    assert ok and result["destination"] == "CCU"


def test_a_missing_token_on_the_agent_side_gives_the_model_a_next_step(server_url):
    ok, result = mcp_client.call_server_tool({"MCP_URL": server_url}, "read_only", "call_tool", {"name": "trip_list", "arguments": {}})
    assert not ok and "WINGSPAN_VIEW_TOKEN" in result["error"]


async def test_identical_tokens_are_refused(connect, monkeypatch):
    import policy
    monkeypatch.setattr(policy, "tokens", lambda: {"read_only": VIEW, "editor": VIEW})
    async with connect(None, token=VIEW) as client:
        is_error, text = await call(client, "trip_list")
    assert is_error and "identical" in text
