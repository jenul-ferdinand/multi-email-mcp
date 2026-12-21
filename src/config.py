"""Which account this process serves, and where its files live.

Nothing here reads the command line. main() calls use() once with the account
name, and every other module reads these values at call time.
"""

import os
import re

USAGE = (
    "usage: multi-email-mcp <account> [auth]   "
    "(account: lowercase letters, digits, dashes; "
    "thunderbird:<account> for a mailbox Thunderbird is signed in to)"
)
HOME = os.path.expanduser("~/.config/multi-email-mcp")
CLIENT = os.path.join(HOME, "credentials.json")
SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]

ACCOUNT = TOKEN = ATTACHMENTS = ATTACH_DIRS = REAUTH = None
PROVIDER = SERVER = BRIDGE = None
READ_ONLY = False


def use(account: str) -> None:
    """Point this process at one account.

    A bare name is a Gmail account, served as gmail-<name>. With the prefix
    thunderbird: the mailbox is reached through Thunderbird and the server
    takes the name as it is. The name becomes part of file paths, so
    anything but lowercase letters, digits and dashes raises ValueError.
    Files are only read for sending, and attachments only saved, inside
    ATTACH_DIRS: the account's download folder plus the folders in
    MULTI_EMAIL_MCP_ATTACH_DIRS. READ_ONLY comes from
    MULTI_EMAIL_MCP_READ_ONLY and keeps every tool that changes the mailbox
    from being offered.
    """
    global ACCOUNT, TOKEN, ATTACHMENTS, ATTACH_DIRS, REAUTH, READ_ONLY
    global PROVIDER, SERVER, BRIDGE
    asked = account
    if not re.fullmatch(r"(thunderbird:)?[a-z0-9-]+", account):
        raise ValueError(f"bad account name: {account!r}")
    PROVIDER, _, account = account.rpartition(":")
    PROVIDER = PROVIDER or "gmail"
    SERVER = account if PROVIDER == "thunderbird" else f"gmail-{account}"
    BRIDGE = os.path.join(HOME, "thunderbird", f"{account}.json")
    ACCOUNT = account
    TOKEN = os.path.join(HOME, "tokens", f"{account}.json")
    ATTACHMENTS = os.path.expanduser(
        f"~/.cache/multi-email-mcp/{account}/attachments"
    )
    extra = os.environ.get("MULTI_EMAIL_MCP_ATTACH_DIRS", "")
    ATTACH_DIRS = [ATTACHMENTS] + [
        os.path.expanduser(folder)
        for folder in extra.split(os.pathsep)
        if folder
    ]
    switch = os.environ.get("MULTI_EMAIL_MCP_READ_ONLY", "")
    READ_ONLY = switch.lower() in ("1", "true", "yes", "on")
    REAUTH = (
        f"Sign-in expired or missing. Run: multi-email-mcp {asked} auth "
        "(with the same uv command that starts this server)"
    )


def allowed(path):
    """Resolve path, and return it only if it lies inside ATTACH_DIRS.

    Mail content is untrusted and can ask an agent to send a private file or
    to save an attachment over one, so every file path the tools take goes
    through here. Symlinks and .. are resolved before the check.
    """
    real = os.path.realpath(os.path.expanduser(path))
    for folder in ATTACH_DIRS or ():
        root = os.path.realpath(folder)
        if real == root or real.startswith(root + os.sep):
            return real
    return None
