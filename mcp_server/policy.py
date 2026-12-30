"""Who may do what. Two roles:  read_only (the default)  and  editor.

A tool that CHANGES data is refused for a read_only caller. The role is not an argument the model can set.

Two ways to learn the role:
  1. TOKENS (when WINGSPAN_VIEW_TOKEN and/or WINGSPAN_EDIT_TOKEN are set): the caller sends `Authorization: Bearer <token>`.
     The view token means read_only, the edit token means editor. No token or a wrong one: nothing runs. The X-Wingspan-Role header is ignored.
  2. DEV MODE (no tokens set): the X-Wingspan-Role header says read_only or editor. Fine on your own laptop, not real security.
"""
import hmac

from config import setting
from problems import ToolProblem

ROLES = ("read_only", "editor")
WRITE_TOOLS = {"trip_add", "trip_update", "trip_delete"}


def tokens() -> dict:
    """role -> secret. Read on every request, so a changed .env needs only a server restart (or none, if set in the environment)."""
    return {"read_only": setting("WINGSPAN_VIEW_TOKEN"), "editor": setting("WINGSPAN_EDIT_TOKEN")}


def auth_enabled() -> bool:
    return any(tokens().values())


def role_from_token(authorization: str) -> str:
    given = authorization.strip()
    if given.lower().startswith("bearer "):
        given = given[7:].strip()
    else:
        given = ""
    if not given:
        raise ToolProblem("Authentication required: this tool server only accepts calls that carry a token. Do not retry. "
                          "Tell the user to set WINGSPAN_VIEW_TOKEN and WINGSPAN_EDIT_TOKEN in the .env file and restart the Wingspan server.")
    both = tokens()
    if both["read_only"] and both["read_only"] == both["editor"]:
        raise ToolProblem("The view token and the edit token in .env are identical, so the server cannot tell a reader from an editor. Do not retry. "
                          "Tell the user to make them two different random strings and restart both servers.")
    # compare_digest takes the same time however many characters match, so the answer does not leak the token
    for role in ("editor", "read_only"):
        secret = tokens()[role]
        if secret and hmac.compare_digest(given.encode(), secret.encode()):
            return role
    raise ToolProblem("Authentication failed: the token was not recognised. Do not retry. "
                      "Tell the user that the tokens in the .env file do not match the ones the tool server was started with.")


def role_from_headers(headers: dict) -> str:
    if auth_enabled():
        return role_from_token(headers.get("authorization") or "")
    role = (headers.get("x-wingspan-role") or "read_only").strip().lower()
    if role not in ROLES:
        raise ToolProblem(f"Unknown caller role {role!r}. Valid roles: {', '.join(ROLES)}. Tell the user the connection is misconfigured; do not retry.")
    return role


def require_role(tool: str, role: str) -> None:
    if tool in WRITE_TOOLS and role != "editor":
        raise ToolProblem(
            f"Permission denied: {tool} changes data, and this caller's role is {role!r}. Do not retry. "
            "Tell the user that an editor must approve this change, then continue with read-only tools (trip_list, trip_get, weather_at_airport, show_trip_dashboard)."
        )
