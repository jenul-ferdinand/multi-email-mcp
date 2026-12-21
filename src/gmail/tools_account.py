"""Tools about the signed-in account itself."""

from multi_email_mcp.gmail import auth
from multi_email_mcp.gmail.models import (
    Profile,
)
from multi_email_mcp.shared.registry import reads


@reads
def get_profile() -> Profile:
    """Return the signed-in address and mailbox totals.

    Use it to confirm which account this server reads.
    """
    p = auth.call(auth.client().users().getProfile(userId="me"))
    return Profile(
        email_address=p["emailAddress"],
        messages_total=p.get("messagesTotal", 0),
        threads_total=p.get("threadsTotal", 0),
    )
