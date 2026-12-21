"""The add-on's changing commands, on a real mailbox. Skipped unless asked.

Run it with MULTI_EMAIL_MCP_LIVE=thunderbird:<account>,
MULTI_EMAIL_MCP_LIVE_CHANGES=1 and Thunderbird open. It moves the newest
inbox message into a scratch folder and back, marking it on the way, and
leaves it as it found it. The scratch folder stays: nothing here deletes.
"""

import os

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp.shared import config
from multi_email_mcp.thunderbird import tools_folders, tools_messages
from multi_email_mcp.thunderbird.models import Filter

LIVE = os.environ.get("MULTI_EMAIL_MCP_LIVE", "")
CHANGES = os.environ.get("MULTI_EMAIL_MCP_LIVE_CHANGES", "")
SCRATCH = "zz mcp test"


def only(folder):
    found = tools_messages.search_messages(folder=folder).messages
    assert len(found) == 1
    return found[0]


@pytest.mark.skipif(not (LIVE and CHANGES), reason="live changes not asked")
def test_a_message_goes_round_every_changing_tool_and_comes_back():
    config.use(LIVE)
    roles = {f.role: f.path for f in tools_folders.list_folders() if f.role}
    inbox, trash = roles["inbox"], roles["trash"]
    paths = {f.path for f in tools_folders.list_folders()}
    if f"/{SCRATCH}" not in paths | {f"/{SCRATCH} 2"}:
        tools_folders.create_folder(SCRATCH)
    elif f"/{SCRATCH} 2" in paths:
        tools_folders.rename_folder(f"/{SCRATCH} 2", SCRATCH)
    scratch = f"/{SCRATCH}"
    assert tools_messages.search_messages(folder=scratch).total == 0
    first = tools_messages.search_messages(
        folder=inbox, max_results=1
    ).messages[0]

    moved = tools_messages.move_messages([first.id], scratch)
    try:
        assert moved.folder == scratch and only(scratch).id == moved.ids[0]
        flipped = tools_messages.mark_messages(
            moved.ids, flagged=not first.flagged
        )
        assert flipped[0].flagged is not first.flagged
        where = Filter(folder=scratch)
        with pytest.raises(ToolError, match="1 messages match, not 2"):
            tools_messages.move_matching(where, inbox, 2)
        marked = tools_messages.mark_matching(where, 1, flagged=first.flagged)
        assert marked.count == 1 and only(scratch).flagged is first.flagged
        binned = tools_messages.trash_messages(moved.ids)
        assert binned.folder == trash
        tools_messages.move_messages(binned.ids, scratch)
        renamed = tools_folders.rename_folder(scratch, f"{SCRATCH} 2")
        scratch = renamed.path
        assert only(scratch).subject == first.subject
    finally:
        back = tools_messages.move_matching(Filter(folder=scratch), inbox, 1)
    assert back.count == 1
    again = tools_messages.get_message(first.id, format="metadata")
    assert (again.read, again.flagged) == (first.read, first.flagged)
