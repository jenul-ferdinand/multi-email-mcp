"""Tools that send mail. Sending cannot be undone."""

import email
import email.policy
from email.utils import formataddr, getaddresses

from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp.gmail import auth, compose, parsing
from multi_email_mcp.gmail.models import SentMessage
from multi_email_mcp.shared.registry import permanent


def _sent(m, msg=None):
    thread_id = m.get("threadId", "")
    return SentMessage(
        message_id=m["id"],
        thread_id=thread_id,
        view_url=auth.view_url(thread_id),
        to=str(msg["To"] or "") if msg else "",
        cc=str(msg["Cc"] or "") if msg else "",
    )


def _send(gmail, msg, thread_id=""):
    request = (
        gmail.users()
        .messages()
        .send(
            userId="me",
            body={"threadId": thread_id} if thread_id else {},
            media_body=compose.upload(msg),
        )
    )
    return _sent(auth.call(request, retries=0), msg)


def _signature(wanted):
    return auth.signature() if wanted else ""


@permanent
def send_message(
    to: str = "",
    subject: str = "",
    body: str = "",
    cc: str = "",
    bcc: str = "",
    draft_id: str = "",
    html_body: str = "",
    attachments: list[str] | None = None,
    inline_images: list[str] | None = None,
    include_signature: bool = False,
) -> SentMessage:
    """Send an email now, or send an existing draft.

    Sending cannot be undone, so only call this when the user asked for this
    message to go out. Give draft_id to send a draft as it is; the other
    arguments are then ignored. Otherwise give at least one recipient in to,
    cc or bcc, comma-separated.

    body is plain text; html_body is an optional rich version of it.
    attachments and inline_images are file paths inside the folders this
    server may send from, and html_body shows an inline image where it has
    an img whose src is cid:image0, cid:image1 and so on. include_signature
    adds the account's Gmail signature.
    """
    if not (draft_id or to or cc or bcc):
        raise ToolError("Give at least one recipient in to, cc or bcc.")
    gmail = auth.client()
    if draft_id:
        request = (
            gmail.users().drafts().send(userId="me", body={"id": draft_id})
        )
        return _sent(auth.call(request, retries=0))
    msg = compose.new(
        to,
        subject,
        body,
        cc,
        bcc,
        html_body=html_body,
        attachments=attachments,
        inline_images=inline_images,
        signature=_signature(include_signature),
    )
    return _send(gmail, msg)


@permanent
def reply(
    message_id: str,
    body: str = "",
    reply_all: bool = False,
    html_body: str = "",
    attachments: list[str] | None = None,
    inline_images: list[str] | None = None,
    include_signature: bool = False,
) -> SentMessage:
    """Reply now to one message, inside its thread.

    Sending cannot be undone, so only call this when the user asked for this
    reply to go out. The reply goes to the sender, or to their Reply-To
    address; a reply to a message this account sent goes to the people it
    was sent to. reply_all copies in everyone else on the original. The
    result names the recipients. To answer a
    thread, give the id of its last message. Give body, html_body or both:
    body is plain text and html_body an optional rich version of it.
    attachments and inline_images are file paths inside the folders this
    server may send from, and html_body shows an inline image where it has
    an img whose src is cid:image0, cid:image1 and so on. include_signature
    adds the account's Gmail signature.
    """
    if not (body or html_body):
        raise ToolError("Give the reply a body or an html_body.")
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
    me = auth.address().lower()
    mine = me in {a.lower() for _, a in getaddresses([h.get("from", "")])}
    to = h.get("to", "") if mine else h.get("reply-to") or h.get("from", "")
    cc = ""
    if reply_all:
        skip = {me} | {a.lower() for _, a in getaddresses([to])}
        others = getaddresses([h.get("to", ""), h.get("cc", "")])
        cc = ", ".join(
            formataddr(pair)
            for pair in others
            if pair[1] and pair[1].lower() not in skip
        )
    msg = compose.new(
        to,
        compose.prefixed(h.get("subject", ""), "Re:"),
        body,
        cc,
        html_body=html_body,
        attachments=attachments,
        inline_images=inline_images,
        signature=_signature(include_signature),
    )
    compose.thread_under(msg, h)
    return _send(gmail, msg, m.get("threadId", ""))


@permanent
def forward(
    message_id: str,
    to: str,
    body: str = "",
    cc: str = "",
    bcc: str = "",
    html_body: str = "",
    attachments: list[str] | None = None,
    inline_images: list[str] | None = None,
    include_signature: bool = False,
) -> SentMessage:
    """Forward one message now, with its attachments, inside its thread.

    Sending cannot be undone, so only call this when the user asked for this
    forward to go out. The original is quoted as plain text, so its
    formatting and the images shown inside it are not carried. body is an
    optional note placed above it, and html_body a rich version of that
    note. attachments adds files to the ones the original carries.
    Recipients are comma-separated.
    attachments and inline_images are file paths inside the folders this
    server may send from, and html_body shows an inline image where it has
    an img whose src is cid:image0, cid:image1 and so on. include_signature
    adds the account's Gmail signature.
    """
    gmail = auth.client()
    m = auth.call(
        gmail.users().messages().get(userId="me", id=message_id, format="raw")
    )
    original = email.message_from_bytes(
        parsing.b64(m["raw"]), policy=email.policy.default
    )
    msg = compose.forward(
        original,
        to,
        body,
        cc,
        bcc,
        html_body=html_body,
        attachments=attachments,
        inline_images=inline_images,
        signature=_signature(include_signature),
    )
    return _send(gmail, msg, m.get("threadId", ""))
