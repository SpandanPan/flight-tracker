"""Settings for the MCP server: environment variables first, then the repo's .env file (same file the Wingspan server uses)."""
import os
import re
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def _dotenv() -> dict:
    values = {}
    if ENV_FILE.exists():
        for raw in ENV_FILE.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^(?:export\s+)?([A-Za-z_][\w]*)\s*=\s*(.*)$", raw.strip())
            if m and not raw.strip().startswith("#"):
                v = m.group(2).strip()
                v = v[1:-1] if len(v) > 1 and v[0] == v[-1] and v[0] in "'\"" else re.sub(r"\s+#.*$", "", v)
                if v:
                    values[m.group(1)] = v
    return values


def setting(name: str, default: str = "") -> str:
    return os.environ.get(name) or _dotenv().get(name) or default
