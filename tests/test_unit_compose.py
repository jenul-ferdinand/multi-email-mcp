"""Building outgoing messages."""

from email.message import EmailMessage

from multi_email_mcp import compose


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
    text = msg.get_body().get_content()
    assert "From: ann@x.test" in text and "Pay now" in text
    assert "<p>" not in text
