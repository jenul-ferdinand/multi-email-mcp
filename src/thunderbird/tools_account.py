"""Tools about the mailbox itself."""

from multi_email_mcp.shared.registry import reads
from multi_email_mcp.thunderbird import link
from multi_email_mcp.thunderbird.models import MailboxProfile


@reads
def get_profile() -> MailboxProfile:
    """Return the mailbox address and how many folders it has.

    Use it to confirm which account this server reads.
    """
    p = link.call("profile")
    return MailboxProfile(email_address=p["address"], folder_count=p["folders"])
