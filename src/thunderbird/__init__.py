"""A mailbox Thunderbird is signed in to. Importing registers its tools."""

from multi_email_mcp.thunderbird import (  # noqa: F401
    tools_account,
    tools_attachments,
    tools_folders,
    tools_messages,
)
from multi_email_mcp.thunderbird.link import busy, sign_in, start  # noqa: F401
