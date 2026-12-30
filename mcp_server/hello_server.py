"""Step 1: the smallest MCP server that proves the setup works.

It has two tools:
  add       a normal tool: takes two numbers, returns a number (what the agent will call most of the time)
  hello_ui  a tool that returns a Prefab UI instead of text (what the dashboard will use later)

Run the live preview (opens a page in your browser):   fastmcp dev apps mcp_server/hello_server.py
Run it with no UI, as a plain MCP server:               python3 mcp_server/hello_server.py
"""
from fastmcp import FastMCP
from prefab_ui.app import PrefabApp
from prefab_ui.components import Column, DataTable, DataTableColumn, Text

mcp = FastMCP("Wingspan Hello")


@mcp.tool
def add(a: int, b: int) -> int:
    """Add two whole numbers and return the sum."""
    return a + b


@mcp.tool(app=True)
def hello_ui() -> PrefabApp:
    """Show a tiny table, to prove that Prefab UIs render."""
    rows = [
        {"airport": "BLR", "city": "Bengaluru"},
        {"airport": "CCU", "city": "Kolkata"},
    ]
    with PrefabApp() as app:
        with Column(gap=4, css_class="p-6"):
            Text("Hello from Wingspan")
            DataTable(
                columns=[
                    DataTableColumn(key="airport", header="Airport", sortable=True),
                    DataTableColumn(key="city", header="City", sortable=True),
                ],
                rows=rows,
            )
    return app


if __name__ == "__main__":
    mcp.run()
