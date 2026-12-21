"""The real add-on in a running Thunderbird. Skipped unless asked for.

Run it with MULTI_EMAIL_MCP_LIVE=thunderbird:<account> and Thunderbird open.
It is the only test that runs the add-on's own script.
"""

import os

import pytest

from multi_email_mcp.shared import config
from multi_email_mcp.thunderbird import tools

LIVE = os.environ.get("MULTI_EMAIL_MCP_LIVE", "")


@pytest.mark.skipif(not LIVE, reason="MULTI_EMAIL_MCP_LIVE is not set")
def test_the_addon_answers_every_kind_of_read():
    config.use(LIVE)
    assert "@" in tools.get_profile().email_address
    assert any(folder.role == "inbox" for folder in tools.list_folders())
    found = tools.search_messages(max_results=1)
    assert found.total >= len(found.messages) == 1
    message = tools.get_message(found.messages[0].id, format="metadata")
    assert message.id == found.messages[0].id and message.body == ""
