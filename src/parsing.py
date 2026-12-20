"""Turn Gmail API message payloads into headers, text and attachment parts."""

import base64
import re
from datetime import datetime
from html.parser import HTMLParser

from multi_email_mcp import auth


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


def _html_to_text(html):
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


def body(gmail, msg):
    plain, html = [], []
    for part in _parts(msg.get("payload", {})):
        mime = part.get("mimeType", "")
        if part.get("filename") or mime not in ("text/plain", "text/html"):
            continue
        body = part.get("body", {})
        data = body.get("data")
        if not data and body.get("attachmentId"):
            data = auth.call(
                gmail.users()
                .messages()
                .attachments()
                .get(userId="me", messageId=msg["id"], id=body["attachmentId"])
            ).get("data")
        if data:
            (plain if mime == "text/plain" else html).append(
                b64(data).decode("utf-8", "replace")
            )
    if plain:
        return "\n".join(plain).strip()
    return _html_to_text("\n".join(html)) if html else ""


def attachments(msg):
    found = []
    for part in _parts(msg.get("payload", {})):
        if part.get("filename") and part.get("body", {}).get("attachmentId"):
            found.append(part)
    return found
