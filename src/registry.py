"""The list of MCP tools, filled as the tools_* modules are imported.

Each tool is defined under one of three marks, and server.build() registers
them all. The mark says what the tool does to the mailbox, which decides
whether read-only mode offers it and which hints a client is given.
"""

from mcp.types import ToolAnnotations

TOOLS = []
KINDS = {}
ANNOTATIONS = {
    "read": ToolAnnotations(read_only_hint=True),
    "change": ToolAnnotations(read_only_hint=False, destructive_hint=False),
    "permanent": ToolAnnotations(read_only_hint=False, destructive_hint=True),
}


def _mark(kind, doc):
    def register(fn):
        TOOLS.append(fn)
        KINDS[fn] = kind
        return fn

    register.__doc__ = doc
    return register


def tools(provider):
    """The tools of one provider: thunderbird, or gmail for all the rest."""
    return [
        fn
        for fn in TOOLS
        if fn.__module__.endswith("tools_thunderbird")
        == (provider == "thunderbird")
    ]


reads = _mark("read", "A tool that leaves the mailbox as it is.")
changes = _mark("change", "A tool whose change to the mailbox can be undone.")
permanent = _mark("permanent", "A tool that sends mail or deletes for good.")
