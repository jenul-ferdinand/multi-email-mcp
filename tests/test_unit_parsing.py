"""Message payloads to headers, text and attachment parts."""

import base64

from multi_email_mcp import parsing


def b64(text):
    return base64.urlsafe_b64encode(text.encode()).decode()


def part(mime, text=None, **extra):
    body = {"data": b64(text)} if text is not None else {}
    return {"mimeType": mime, "body": body, **extra}


def test_html_to_text_keeps_link_targets_and_drops_scripts():
    text = parsing._html_to_text(
        '<head><title>t</title></head><p>Pay <a href="https://x.test/p">here'
        "</a></p><script>track()</script><style>p{}</style>"
    )
    assert text == "Pay here ( https://x.test/p )"


def test_html_to_text_breaks_blocks_and_collapses_space():
    text = parsing._html_to_text("<div>one&nbsp; two</div><div>three</div>")
    assert text == "one two\nthree"


def test_html_to_text_ignores_non_http_links():
    assert parsing._html_to_text('<a href="mailto:a@b.c">mail</a>') == "mail"


def test_b64_accepts_missing_padding():
    assert parsing.b64("aGk") == b"hi"


def test_headers_are_lowercased():
    msg = {"payload": {"headers": [{"name": "SUBJECT", "value": "Hi"}]}}
    assert parsing.headers(msg) == {"subject": "Hi"}
    assert parsing.headers({}) == {}


def test_date_is_local_iso_to_the_minute():
    date = parsing.date({"internalDate": "1700000000000"})
    assert len(date) == len("2023-11-14T22:13+00:00")


def test_body_prefers_plain_text_over_html():
    msg = {
        "id": "m",
        "payload": {
            "mimeType": "multipart/alternative",
            "parts": [
                part("text/html", "<p>rich</p>"),
                part("text/plain", "plain"),
            ],
        },
    }
    assert parsing.body(None, msg) == "plain"


def test_body_falls_back_to_html_in_nested_parts():
    msg = {
        "id": "m",
        "payload": {
            "mimeType": "multipart/mixed",
            "parts": [
                {
                    "mimeType": "multipart/alternative",
                    "parts": [part("text/html", "<p>only <b>html</b></p>")],
                }
            ],
        },
    }
    assert parsing.body(None, msg) == "only html"


def test_body_skips_text_files_sent_as_attachments():
    msg = {
        "id": "m",
        "payload": {"parts": [part("text/plain", "notes", filename="n.txt")]},
    }
    assert parsing.body(None, msg) == ""


def test_attachments_found_at_any_depth_and_inline_parts_skipped():
    pdf = {
        "mimeType": "application/pdf",
        "filename": "a.pdf",
        "body": {"attachmentId": "x", "size": 1},
    }
    msg = {
        "payload": {
            "parts": [
                part("text/plain", "hi"),
                {"mimeType": "multipart/mixed", "parts": [pdf]},
                part("image/png", filename="inline.png"),
            ]
        }
    }
    assert parsing.attachments(msg) == [pdf]
