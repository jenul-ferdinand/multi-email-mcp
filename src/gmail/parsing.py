"""Turn Gmail API message payloads into headers, text and attachment parts."""

import base64
import email
import email.policy
import re

from multi_email_mcp.gmail import auth
from multi_email_mcp.gmail.models import Message
from multi_email_mcp.shared.models import Attachment
from multi_email_mcp.shared.text import html_to_text, local_time


def b64(data):
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def headers(msg):
    return {
        h["name"].lower(): h["value"]
        for h in msg.get("payload", {}).get("headers", [])
    }


def address(sender):
    """The bare address in a From header, lowercased, or "" without one.

    The sender chose this text, so an address with a character that Gmail's
    search gives a meaning to, such as a quote or a brace, is not accepted.
    No address is longer than 254 characters, and without that limit a long
    header with no @ in it would take the pattern many seconds.
    """
    found = re.findall(r"[\w.!#$%&'*+/=?^`~-]{1,254}@[\w.-]{1,254}", sender)
    return found[-1].lower() if found else ""


def list_unsubscribe(h):
    """How a message lets you unsubscribe, and its one-click address or "".

    h is what headers() returns. One-click (RFC 8058) needs an HTTPS address
    and a List-Unsubscribe-Post header. RFC 2369 says to ignore whitespace
    inside an address, and some senders do put it there.
    """
    links = "".join(h.get("list-unsubscribe", "").split())
    post = "".join(h.get("list-unsubscribe-post", "").split())
    https = re.search(r"<(https://[^<>]+)>", links, re.IGNORECASE)
    if https and post.lower() == "list-unsubscribe=one-click":
        return "one-click", https[1]
    if re.search(r"<https?://", links, re.IGNORECASE):
        return "link", ""
    if re.search(r"<mailto:", links, re.IGNORECASE):
        return "mailto", ""
    return "none", ""


def date(msg):
    return local_time(int(msg.get("internalDate", 0)))


def _parts(payload):
    yield payload
    for part in payload.get("parts", []) or []:
        yield from _parts(part)


def _texts(gmail, msg):
    """The text/plain and text/html parts of a message, each joined."""
    plain, html = [], []
    for part in _parts(msg.get("payload", {})):
        mime = part.get("mimeType", "")
        if part.get("filename") or mime not in ("text/plain", "text/html"):
            continue
        content = part.get("body", {})
        data = content.get("data")
        if not data and content.get("attachmentId"):
            data = auth.call(
                gmail.users()
                .messages()
                .attachments()
                .get(
                    userId="me", messageId=msg["id"], id=content["attachmentId"]
                )
            ).get("data")
        if data:
            (plain if mime == "text/plain" else html).append(
                b64(data).decode("utf-8", "replace")
            )
    return "\n".join(plain).strip(), "\n".join(html)


def body(gmail, msg):
    plain, html = _texts(gmail, msg)
    return plain or (html_to_text(html) if html else "")


def html(gmail, msg):
    return _texts(gmail, msg)[1]


def attachments(msg):
    found = []
    for part in _parts(msg.get("payload", {})):
        if part.get("filename") and part.get("body", {}).get("attachmentId"):
            found.append(part)
    return found


FORMATS = {"text": "full", "html": "full", "metadata": "metadata", "raw": "raw"}


def message(gmail, m, max_chars, format="text"):
    """Turn one message resource into a Message.

    format is text, html, metadata or raw. raw expects a resource fetched
    with format=raw, and reads the headers out of the source.
    """
    if format == "raw":
        source = b64(m.get("raw", ""))
        parsed = email.message_from_bytes(source, policy=email.policy.default)
        h = {name.lower(): str(value) for name, value in parsed.items()}
        text = source.decode("utf-8", "replace")
        return Message(
            id=m["id"],
            thread_id=m.get("threadId", ""),
            view_url=auth.view_url(m.get("threadId", "")),
            sender=h.get("from", ""),
            to=h.get("to", ""),
            cc=h.get("cc", ""),
            date=date(m),
            subject=h.get("subject", ""),
            label_ids=m.get("labelIds", []),
            body="",
            truncated=len(text) > max_chars,
            attachments=None,
            raw=text[:max_chars],
        )
    h = headers(m)
    plain, source = ("", "") if format == "metadata" else _texts(gmail, m)
    text = plain or (html_to_text(source) if source else "")
    shown = source if format == "html" else ""
    return Message(
        id=m["id"],
        thread_id=m.get("threadId", ""),
        view_url=auth.view_url(m.get("threadId", "")),
        sender=h.get("from", ""),
        to=h.get("to", ""),
        cc=h.get("cc", ""),
        date=date(m),
        subject=h.get("subject", ""),
        label_ids=m.get("labelIds", []),
        body=text[:max_chars],
        truncated=len(text) > max_chars or len(shown) > max_chars,
        attachments=None
        if format == "metadata"
        else [
            Attachment(
                index=i,
                filename=p["filename"],
                mime_type=p.get("mimeType", ""),
                size=p["body"].get("size", 0),
            )
            for i, p in enumerate(attachments(m))
        ],
        html_body=shown[:max_chars],
    )
