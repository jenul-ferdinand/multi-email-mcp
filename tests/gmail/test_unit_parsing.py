"""Message payloads to headers, text and attachment parts."""

import base64
import time

import pytest

from multi_email_mcp.gmail import parsing

POST = "List-Unsubscribe=One-Click"


def b64(text):
    return base64.urlsafe_b64encode(text.encode()).decode()


def part(mime, text=None, **extra):
    body = {"data": b64(text)} if text is not None else {}
    return {"mimeType": mime, "body": body, **extra}


def test_b64_accepts_missing_padding():
    assert parsing.b64("aGk") == b"hi"


def test_headers_are_lowercased():
    msg = {"payload": {"headers": [{"name": "SUBJECT", "value": "Hi"}]}}
    assert parsing.headers(msg) == {"subject": "Hi"}
    assert parsing.headers({}) == {}


@pytest.mark.parametrize(
    ("sender", "address"),
    [
        ("Shop <News@Shop.test>", "news@shop.test"),
        ("a+b@shop.test <a+b@shop.test>", "a+b@shop.test"),
        ("Shop, Inc. <a@shop.test>", "a@shop.test"),
        ("ann@x.test (Ann)", "ann@x.test"),
        ('"help@bank.test" <a@evil.test>', "a@evil.test"),
        ('Shop <"a\\" OR in:anywhere"@evil.test>', ""),
        ("Shop", ""),
    ],
)
def test_address_is_one_that_is_safe_in_a_search(sender, address):
    assert parsing.address(sender) == address


def test_address_is_quick_on_a_long_crafted_header():
    start = time.perf_counter()
    assert parsing.address("a" * 60_000) == ""
    assert time.perf_counter() - start < 2


@pytest.mark.parametrize(
    ("links", "post", "found"),
    [
        (
            "<mailto:off@s.test>, <https://s.test/u?a=1>",
            POST,
            ("one-click", "https://s.test/u?a=1"),
        ),
        (
            "<https://s.test/u?\r\n a=1>",
            POST,
            ("one-click", "https://s.test/u?a=1"),
        ),
        ("<https://s.test/u>", "", ("link", "")),
        ("<http://s.test/u>", POST, ("link", "")),
        ("<mailto:off@s.test>", POST, ("mailto", "")),
        ("https://s.test/u", POST, ("none", "")),
        ("", "", ("none", "")),
    ],
)
def test_list_unsubscribe_tells_one_click_from_the_rest(links, post, found):
    h = {"list-unsubscribe": links, "list-unsubscribe-post": post}
    assert parsing.list_unsubscribe(h) == found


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
