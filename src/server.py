"""MCP server for one Gmail account, over stdio.

multi-email-mcp <account>         start the server (what Claude Code runs)
multi-email-mcp <account> auth    sign that account in, rewrite its token

The tools live in the tools_* modules, grouped by what they act on.
"""

import sys

from mcp.server.mcpserver import MCPServer

from multi_email_mcp import (  # noqa: F401
    auth,
    config,
    tools_account,
    tools_attachments,
    tools_drafts,
    tools_labels,
    tools_messages,
    tools_send,
    tools_threads,
)
from multi_email_mcp.registry import TOOLS


def build() -> MCPServer:
    """Make the server for the account config.use() selected."""
    mcp = MCPServer(f"gmail-{config.ACCOUNT}")
    for fn in TOOLS:
        mcp.add_tool(fn)
    return mcp


def main():
    args = sys.argv[1:]
    if not args or args[1:] not in ([], ["auth"]):
        sys.exit(config.USAGE)
    try:
        config.use(args[0])
    except ValueError:
        sys.exit(config.USAGE)
    if args[1:] == ["auth"]:
        auth.sign_in()
    else:
        build().run()
