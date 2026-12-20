"""The list of MCP tools, filled as the tools_* modules are imported."""

TOOLS = []


def tool(fn):
    """Mark a function as an MCP tool; server.build() registers them all."""
    TOOLS.append(fn)
    return fn
