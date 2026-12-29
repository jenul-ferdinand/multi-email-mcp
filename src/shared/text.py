"""Text helpers every provider needs: HTML to plain text, and local time."""

import re
from datetime import datetime
from html.parser import HTMLParser

BLOCK_END = "\v"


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
            "h5",
            "h6",
            "table",
            "blockquote",
            "address",
            "article",
            "aside",
            "center",
            "dd",
            "details",
            "dl",
            "dt",
            "fieldset",
            "figcaption",
            "figure",
            "footer",
            "form",
            "header",
            "hr",
            "legend",
            "main",
            "nav",
            "ol",
            "pre",
            "section",
            "summary",
            "ul",
        }
    )

    def __init__(self):
        super().__init__()
        self.out, self.skip, self.href = [], 0, None

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "title"):
            self.skip += 1
        if tag in self.BLOCK:
            self.out.append("\n")
        if tag in ("td", "th"):
            self.out.append(" ")
        if tag == "a":
            self.href = dict(attrs).get("href")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "title") and self.skip:
            self.skip -= 1
        if tag in self.BLOCK:
            self.out.append(BLOCK_END)
        if tag == "a" and self.href:
            if self.href.startswith("http"):
                self.out.append(f" ( {self.href} )")
            self.href = None

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def _gap(run):
    """What a run of whitespace becomes: its line breaks, or one space.

    The end of a block breaks the line only where nothing else in the run
    does, so table rows do not drift apart.
    """
    breaks = run[0].count("\n")
    if not breaks and BLOCK_END in run[0]:
        breaks = 1
    return "\n" * breaks or " "


def html_to_text(html):
    p = _Text()
    p.feed(html)
    text = "".join(p.out).replace("\xa0", " ")
    text = re.sub(r"[ \t\r\n\v]+", _gap, text)
    return re.sub(r"\n\s*\n\s*", "\n\n", text).strip()


def local_time(ms):
    """Milliseconds since 1970 as local time, to the minute."""
    return (
        datetime.fromtimestamp(ms / 1000)
        .astimezone()
        .isoformat(timespec="minutes")
    )
