"""Building outgoing messages."""

from email.message import EmailMessage

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp.gmail import compose


def test_prefixed_adds_a_prefix_once():
    assert compose.prefixed("Rates", "Re:") == "Re: Rates"
    assert compose.prefixed("RE: Rates", "Re:") == "RE: Rates"
    assert compose.prefixed("FW: Rates", "Fwd:", ("fw:",)) == "FW: Rates"
    assert compose.prefixed("", "Re:") == "Re:"


def test_new_leaves_out_empty_recipient_headers():
    msg = compose.new("a@x.test", "Hi", "body")
    assert msg["To"] == "a@x.test" and msg["Cc"] is None and msg["Bcc"] is None
    assert msg.get_content().strip() == "body"


def test_thread_under_extends_the_reference_chain():
    msg = compose.new("a@x.test", "Re: Hi", "body")
    compose.thread_under(msg, {"message-id": "<2@x>", "references": "<1@x>"})
    assert msg["In-Reply-To"] == "<2@x>"
    assert msg["References"] == "<1@x> <2@x>"


def test_thread_under_does_nothing_without_a_message_id():
    msg = compose.new("a@x.test", "Hi", "body")
    compose.thread_under(msg, {})
    assert msg["In-Reply-To"] is None


def test_forward_of_html_only_mail_quotes_it_as_text():
    original = EmailMessage()
    original["From"] = "ann@x.test"
    original["Subject"] = "Rates"
    original.set_content("<p>Pay <b>now</b></p>", subtype="html")
    msg = compose.forward(original, "bob@x.test")
    assert msg["Subject"] == "Fwd: Rates"
    plain = msg.get_body(("plain",))
    assert plain is not None
    text = plain.get_content()
    assert "From: ann@x.test" in text and "Pay now" in text
    assert "<p>" not in text


def test_load_reads_allowed_files_and_guesses_their_type(outbox):
    (outbox / "notes").write_bytes(b"x")
    files = compose.load([str(outbox / "rates.pdf"), str(outbox / "notes")])
    assert files == [
        ("rates.pdf", "application", "pdf", b"%PDF-1.7"),
        ("notes", "application", "octet-stream", b"x"),
    ]
    assert compose.load(None) == []


def test_load_refuses_folders_and_missing_files(outbox):
    (outbox / "sub").mkdir()
    for name in ("sub", "missing.pdf"):
        with pytest.raises(ToolError, match="is not a file"):
            compose.load([str(outbox / name)])


def test_load_refuses_more_than_the_gmail_limit(outbox, monkeypatch):
    monkeypatch.setattr(compose, "LIMIT", 10)
    with pytest.raises(ToolError, match="25 MB"):
        compose.load([str(outbox / "rates.pdf")] * 2)


def test_load_checks_the_size_without_reading_the_file(outbox, monkeypatch):
    monkeypatch.setattr(compose, "LIMIT", 5)

    def no_reading(*args, **kwargs):
        raise AssertionError("the file was opened")

    monkeypatch.setattr("builtins.open", no_reading)
    with pytest.raises(ToolError, match="25 MB"):
        compose.load([str(outbox / "rates.pdf")])


def test_upload_goes_resumable_for_large_messages(monkeypatch):
    msg = compose.new("a@x.test", "Hi", "body")
    assert compose.upload(msg).resumable() is False
    monkeypatch.setattr(compose, "RESUMABLE_FROM", 10)
    media = compose.upload(msg)
    assert media.resumable() is True and media.mimetype() == "message/rfc822"
    assert media.chunksize() == 1024 * 1024


def test_forward_carries_an_email_attached_to_the_original():
    inner = EmailMessage()
    inner["Subject"] = "Receipt"
    inner.set_content("paid")
    original = EmailMessage()
    original["Subject"] = "See attached"
    original.set_content("receipt attached")
    original.add_attachment(inner, filename="receipt.eml")
    msg = compose.forward(original, "bob@x.test")
    (attachment,) = msg.iter_attachments()
    assert attachment.get_content_type() == "message/rfc822"
    assert attachment.get_filename() == "receipt.eml"
    assert attachment.get_content()["Subject"] == "Receipt"
