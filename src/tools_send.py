"""Tools that send mail. Sending cannot be undone."""

import email
import email.policy
from email.utils import formataddr, getaddresses

from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp import auth, compose, parsing
from multi_email_mcp.models import SentMessage
from multi_email_mcp.registry import tool


def _send(gmail, msg, thread_id=""):
    body = {"raw": compose.raw(msg)}
    if thread_id:
        body["threadId"] = thread_id
    return _sent(
        auth.call(gmail.users().messages().send(userId="me", body=body))
    )


def _sent(m):
    return SentMessage(message_id=m["id"], thread_id=m.get("threadId", ""))


@tool
def send_message(
    to: str = "",
    subject: str = "",
    body: str = "",
    cc: str = "",
    bcc: str = "",
    draft_id: str = "",
) -> SentMessage:
    """Send an email now, or send an existing draft.

    Sending cannot be undone, so only call this when the user asked for this
    message to go out. Give draft_id to send a draft as it is; the other
    arguments are then ignored. Otherwise give at least one recipient in to,
    cc or bcc, comma-separated. body is plain text.
    """
    if not (draft_id or to or cc or bcc):
        raise ToolError("Give at least one recipient in to, cc or bcc.")
    gmail = auth.client()
    if draft_id:
        return _sent(
            auth.call(
                gmail.users().drafts().send(userId="me", body={"id": draft_id})
            )
        )
    return _send(gmail, compose.new(to, subject, body, cc, bcc))


@tool
def reply(message_id: str, body: str, reply_all: bool = False) -> SentMessage:
    """Reply now to one message, inside its thread.

    Sending cannot be undone, so only call this when the user asked for this
    reply to go out. The reply goes to the sender, or to their Reply-To
    address. reply_all copies in everyone else on the original. To answer a
    thread, give the id of its last message. body is plain text.
    """
    gmail = auth.client()
    m = auth.call(
        gmail.users()
        .messages()
        .get(
            userId="me",
            id=message_id,
            format="metadata",
            metadataHeaders=[
                "From",
                "Reply-To",
                "To",
                "Cc",
                "Subject",
                "Message-ID",
                "References",
            ],
        )
    )
    h = parsing.headers(m)
    to = h.get("reply-to") or h.get("from", "")
    cc = ""
    if reply_all:
        me = auth.call(gmail.users().getProfile(userId="me"))["emailAddress"]
        skip = {me.lower()} | {a.lower() for _, a in getaddresses([to])}
        others = getaddresses([h.get("to", ""), h.get("cc", "")])
        cc = ", ".join(
            formataddr(pair)
            for pair in others
            if pair[1] and pair[1].lower() not in skip
        )
    msg = compose.new(
        to, compose.prefixed(h.get("subject", ""), "Re:"), body, cc
    )
    compose.thread_under(msg, h)
    return _send(gmail, msg, m.get("threadId", ""))


@tool
def forward(
    message_id: str,
    to: str,
    body: str = "",
    cc: str = "",
    bcc: str = "",
) -> SentMessage:
    """Forward one message now, with its attachments.

    Sending cannot be undone, so only call this when the user asked for this
    forward to go out. body is an optional plain-text note placed above the
    forwarded message. Recipients are comma-separated.
    """
    gmail = auth.client()
    m = auth.call(
        gmail.users().messages().get(userId="me", id=message_id, format="raw")
    )
    original = email.message_from_bytes(
        parsing.b64(m["raw"]), policy=email.policy.default
    )
    return _send(gmail, compose.forward(original, to, body, cc, bcc))
