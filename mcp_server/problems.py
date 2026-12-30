"""One exception type for "the caller did something we can explain".

Every message raised with ToolProblem is written FOR THE MODEL: it says what went wrong AND what to do next.
The server turns it into an MCP tool error, so the agent loop sees it as an ordinary failed tool result and can recover.
"""


class ToolProblem(Exception):
    pass
