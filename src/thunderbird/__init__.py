"""A mailbox Thunderbird is signed in to. Importing registers its tools."""

from multi_email_mcp.thunderbird import tools  # noqa: F401
from multi_email_mcp.thunderbird.link import sign_in, start  # noqa: F401
