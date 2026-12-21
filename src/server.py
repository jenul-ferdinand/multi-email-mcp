"""MCP server for one mailbox, over stdio.

multi-email-mcp <account>         start the server (what Claude Code runs)
multi-email-mcp <account> auth    sign that account in, rewrite its token

A bare account is Gmail. thunderbird:<account> reads a mailbox through
Thunderbird, and auth then writes the add-on to install there.

The tools live in the tools_* modules, grouped by what they act on.
"""

import sys

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp import (  # noqa: F401
    auth,
    config,
    thunderbird,
    tools_account,
    tools_attachments,
    tools_drafts,
    tools_labels,
    tools_messages,
    tools_send,
    tools_threads,
    tools_thunderbird,
)
from multi_email_mcp.registry import ANNOTATIONS, KINDS, tools


def build() -> MCPServer:
    """Make the server for the account config.use() selected.

    In read-only mode only the tools that leave the mailbox alone are
    registered. The sign-in itself still holds its full permission.
    """
    mcp = MCPServer(config.SERVER)
    for fn in tools(config.PROVIDER):
        kind = KINDS[fn]
        if config.READ_ONLY and kind != "read":
            continue
        mcp.add_tool(fn, annotations=ANNOTATIONS[kind])
    return mcp


def main():
    args = sys.argv[1:]
    if not args or args[1:] not in ([], ["auth"]):
        sys.exit(config.USAGE)
    try:
        config.use(args[0])
    except ValueError:
        sys.exit(config.USAGE)
    module = thunderbird if config.PROVIDER == "thunderbird" else auth
    if args[1:] == ["auth"]:
        module.sign_in()
        return
    if config.PROVIDER == "thunderbird":
        try:
            thunderbird.listen()
        except ToolError:
            pass
    build().run()
