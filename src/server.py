"""MCP server for one mailbox, over stdio.

multi-email-mcp <account>         start the server (what Claude Code runs)
multi-email-mcp <account> auth    sign that account in, rewrite its token

A bare account is Gmail. thunderbird:<account> reads a mailbox through
Thunderbird, and auth then writes the add-on to install there. Each provider
is a folder, and only the one asked for is loaded.
"""

import sys
from importlib import import_module

from mcp.server.mcpserver import MCPServer

from multi_email_mcp.shared import config, idle
from multi_email_mcp.shared.registry import ANNOTATIONS, KINDS, tools


def provider():
    """Load the provider config.use() selected, registering its tools.

    A provider's own libraries are an extra with its name, so a missing one
    ends the program with the extra to install.
    """
    try:
        return import_module(f"multi_email_mcp.{config.PROVIDER}")
    except ModuleNotFoundError as e:
        if e.name and e.name.startswith("multi_email_mcp"):
            raise
        sys.exit(
            f"{config.PROVIDER} needs libraries that are not installed "
            f"(no {e.name}). Install multi-email-mcp[{config.PROVIDER}] in "
            "place of multi-email-mcp."
        )


def build() -> MCPServer:
    """Make the server for the account config.use() selected.

    In read-only mode only the tools that leave the mailbox alone are
    registered. The sign-in itself still holds its full permission.
    """
    provider()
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
    chosen = provider()
    if args[1:] == ["auth"]:
        chosen.sign_in()
        return
    getattr(chosen, "start", lambda: None)()
    idle.run(build(), getattr(chosen, "busy", lambda: False))
