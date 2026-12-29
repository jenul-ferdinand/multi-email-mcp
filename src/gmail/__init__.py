"""Gmail, through Google's API. Importing this registers its tools."""

from multi_email_mcp.gmail import (  # noqa: F401
    tools_account,
    tools_attachments,
    tools_drafts,
    tools_filters,
    tools_labels,
    tools_matching,
    tools_messages,
    tools_send,
    tools_threads,
)
from multi_email_mcp.gmail.auth import sign_in  # noqa: F401
