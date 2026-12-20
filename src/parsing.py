"""Turn Gmail API message payloads into headers, text and attachment parts."""

import base64
import email
import email.policy
import re
from datetime import datetime
from html.parser import HTMLParser

from multi_email_mcp import auth
from multi_email_mcp.models import Attachment, Message


class _Text(HTMLParser):
    BLOCK = frozenset(
        {
            "p",
            "div",
            "br",
            "tr",
            "li",
            "h1",
            "h2",
            "h3",
            "h4",
            "table",
            "blockquote",
        }
    )

    def __init__(self):
        super().__init__()
        self.out, self.skip, self.href = [], 0, None

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self.skip += 1
        if tag in self.BLOCK:
            self.out.append("\n")
        if tag == "a":
            self.href = dict(attrs).get("href")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head") and self.skip:
            self.skip -= 1
        if tag == "a" and self.href:
            if self.href.startswith("http"):
                self.out.append(f" ( {self.href} )")
            self.href = None

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_to_text(html):
    p = _Text()
    p.feed(html)
    text = "".join(p.out).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n\s*", "\n\n", text).strip()


def b64(data):
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def headers(msg):
    return {
        h["name"].lower(): h["value"]
        for h in msg.get("payload", {}).get("headers", [])
    }


def date(msg):
    ms = int(msg.get("internalDate", 0))
    return (
        datetime.fromtimestamp(ms / 1000)
        .astimezone()
        .isoformat(timespec="minutes")
    )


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
            attachments=[],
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
        attachments=[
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
