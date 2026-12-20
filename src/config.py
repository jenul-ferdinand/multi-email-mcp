"""Which account this process serves, and where its files live.

Nothing here reads the command line. main() calls use() once with the account
name, and every other module reads these values at call time.
"""

import os
import re

USAGE = (
    "usage: multi-email-mcp <account> [auth]   "
    "(account: lowercase letters, digits, dashes)"
)
HOME = os.path.expanduser("~/.config/multi-email-mcp")
CLIENT = os.path.join(HOME, "credentials.json")
SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]

ACCOUNT = TOKEN = ATTACHMENTS = REAUTH = None


def use(account: str) -> None:
    """Point this process at one account.

    The name becomes part of file paths, so anything but lowercase letters,
    digits and dashes raises ValueError.
    """
    global ACCOUNT, TOKEN, ATTACHMENTS, REAUTH
    if not re.fullmatch(r"[a-z0-9-]+", account):
        raise ValueError(f"bad account name: {account!r}")
    ACCOUNT = account
    TOKEN = os.path.join(HOME, "tokens", f"{account}.json")
    ATTACHMENTS = os.path.expanduser(
        f"~/.cache/multi-email-mcp/{account}/attachments"
    )
    REAUTH = (
        f"Sign-in expired or missing. Run: multi-email-mcp {account} auth "
        "(with the same uv command that starts this server)"
    )
