"""Build outgoing mail as RFC 822 messages for the Gmail API."""

import base64
from email.message import EmailMessage

from multi_email_mcp import parsing


def new(to, subject, body, cc="", bcc=""):
    msg = EmailMessage()
    if to:
        msg["To"] = to
    msg["Subject"] = subject
    if cc:
        msg["Cc"] = cc
    if bcc:
        msg["Bcc"] = bcc
    msg.set_content(body)
    return msg


def thread_under(msg, headers):
    """Mark msg as a reply to the message whose lowercased headers are given."""
    if headers.get("message-id"):
        msg["In-Reply-To"] = headers["message-id"]
        msg["References"] = (
            headers.get("references", "") + " " + headers["message-id"]
        ).strip()


def prefixed(subject, prefix, also=()):
    """Put prefix on a subject unless it, or one of also, is there already."""
    if subject.lower().startswith((prefix.lower(), *also)):
        return subject
    return f"{prefix} {subject}".strip()


def forward(original, to, comment="", cc="", bcc=""):
    """Wrap a parsed message as a forward, carrying its attachments."""
    part = original.get_body(preferencelist=("plain", "html"))
    text = part.get_content() if part else ""
    if part is not None and part.get_content_type() == "text/html":
        text = parsing.html_to_text(text)
    quoted = "\n".join(
        [
            "---------- Forwarded message ---------",
            f"From: {original.get('From', '')}",
            f"Date: {original.get('Date', '')}",
            f"Subject: {original.get('Subject', '')}",
            f"To: {original.get('To', '')}",
            "",
            text,
        ]
    )
    subject = prefixed(str(original.get("Subject", "")), "Fwd:", ("fw:",))
    body = f"{comment}\n\n{quoted}" if comment else quoted
    msg = new(to, subject, body, cc, bcc)
    for attachment in original.iter_attachments():
        data = attachment.get_payload(decode=True)
        if data is None:
            continue
        msg.add_attachment(
            data,
            maintype=attachment.get_content_maintype(),
            subtype=attachment.get_content_subtype(),
            filename=attachment.get_filename() or "attachment",
        )
    return msg


def raw(msg):
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()
