"""The tools that work on everything a search matches, with Gmail faked."""

import threading
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp.gmail import auth, tools_matching


def page(first, count, token=None):
    listing = {"messages": [{"id": f"m{first + n}"} for n in range(count)]}
    if token:
        listing["nextPageToken"] = token
    return listing


def sent_by(sender):
    return {"payload": {"headers": [{"name": "From", "value": sender}]}}


def batch_modify(gmail):
    return gmail.users.return_value.messages.return_value.batchModify


def test_count_matching_adds_up_every_page(gmail):
    gmail.queue += [page(0, 500, "next"), page(500, 3)]
    result = tools_matching.count_matching("category:promotions")
    assert (result.messages, result.capped) == (503, False)
    assert gmail.queue == []


def test_count_matching_stops_past_the_cap(gmail, monkeypatch):
    monkeypatch.setattr(tools_matching, "CAP", 4)
    gmail.queue += [page(0, 3, "next"), page(3, 3, "more")]
    result = tools_matching.count_matching("shop")
    assert (result.messages, result.capped) == (4, True)


def test_count_senders_ranks_senders_and_skips_what_failed(gmail):
    gmail.queue += [page(0, 4, "older"), ToolError("Gmail API error 404")]
    gmail.batch.update(
        m0=sent_by("Shop <a@shop.test>"),
        m1=sent_by("Bank <b@bank.test>"),
        m2=sent_by("Shop <a@shop.test>"),
    )
    result = tools_matching.count_senders("in:inbox")
    assert [(s.sender, s.messages) for s in result.senders] == [
        ("Shop <a@shop.test>", 2),
        ("Bank <b@bank.test>", 1),
    ]
    assert result.messages == 3 and result.next_page_token == "older"


def test_modify_matching_changes_nothing_when_the_count_differs(gmail):
    gmail.queue.append(page(0, 3))
    with pytest.raises(ToolError, match="3 messages match, not 2"):
        tools_matching.modify_matching("shop", 2, add_label_ids=["TRASH"])
    batch_modify(gmail).assert_not_called()


def test_modify_matching_refuses_more_than_the_cap(gmail, monkeypatch):
    monkeypatch.setattr(tools_matching, "CAP", 4)
    gmail.queue += [page(0, 3, "next"), page(3, 3)]
    with pytest.raises(ToolError, match="More than 4 messages"):
        tools_matching.modify_matching("shop", 6, add_label_ids=["TRASH"])
    batch_modify(gmail).assert_not_called()


def test_modify_matching_needs_a_label(gmail):
    with pytest.raises(ToolError, match="label"):
        tools_matching.modify_matching("shop", 1)
    assert gmail.retries == []


def test_modify_matching_sends_the_ids_a_thousand_at_a_time(gmail):
    gmail.queue += [
        page(0, 500, "a"),
        page(500, 500, "b"),
        page(1000, 200),
        "",
        "",
    ]
    result = tools_matching.modify_matching(
        "category:promotions", 1200, remove_label_ids=["INBOX"]
    )
    bodies = [c.kwargs["body"] for c in batch_modify(gmail).call_args_list]
    assert [len(body["ids"]) for body in bodies] == [1000, 200]
    assert bodies[1]["ids"][0] == "m1000"
    assert bodies[0]["addLabelIds"] == []
    assert bodies[0]["removeLabelIds"] == ["INBOX"]
    assert result.messages == 1200 and gmail.queue == []


def test_modify_matching_says_how_far_it_got_when_gmail_fails(gmail):
    gmail.queue += [
        page(0, 500, "a"),
        page(500, 500, "b"),
        page(1000, 1),
        "",
        ToolError("Gmail API error 429: slow down"),
    ]
    with pytest.raises(ToolError, match="1000 of 1001 messages were changed"):
        tools_matching.modify_matching("shop", 1001, add_label_ids=["TRASH"])


def mail(sender, links="", post="List-Unsubscribe=One-Click"):
    values = {"From": sender}
    if links:
        values |= {"List-Unsubscribe": links, "List-Unsubscribe-Post": post}
    headers = [{"name": n, "value": v} for n, v in values.items()]
    return {"payload": {"headers": headers}}


@pytest.fixture
def mailbox(gmail, monkeypatch):
    """A list of mail, newest first, that Gmail's searches and reads answer.

    As in Gmail, from:a@x also finds a+tag@x and an empty from: finds all.
    """
    box = []

    def listing(q, maxResults, **_):
        wanted = q.partition("from:")[2].partition(" ")[0]
        name, _, domain = wanted.partition("@")
        found = []
        for i, m in enumerate(box):
            sender = m["payload"]["headers"][0]["value"].lower()
            if wanted in sender or (
                f"{name}+" in sender and f"@{domain}" in sender
            ):
                found.append({"id": str(i)})
        return {"messages": found[:maxResults]}

    messages = gmail.users.return_value.messages.return_value
    messages.list.side_effect = listing
    messages.get.side_effect = lambda id, **_: box[int(id)]
    monkeypatch.setattr(auth, "call", lambda request: request)
    return box


@pytest.fixture
def site(monkeypatch):
    """A web server in the sender's place, on this machine and without TLS.

    It answers with the status its path starts with. site.seen holds every
    request it got, and site.url is its address.
    """
    seen = []

    class Site(BaseHTTPRequestHandler):
        def do_POST(self):
            size = int(self.headers.get("Content-Length", 0))
            seen.append((self.command, self.path, self.rfile.read(size)))
            self.send_response(int(self.path[1:4]))
            self.send_header("Location", "/200/moved")
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_GET = do_POST

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(tools_matching, "HTTPSConnection", HTTPConnection)
    yield SimpleNamespace(
        seen=seen, url=f"https://127.0.0.1:{server.server_port}"
    )
    server.shutdown()
    server.server_close()


@pytest.fixture
def public(monkeypatch):
    """Take every address for a public one, so the site can be reached."""
    monkeypatch.setattr(
        tools_matching, "ip_address", lambda _: SimpleNamespace(is_global=True)
    )


def test_list_bulk_senders_gives_one_row_per_address(mailbox):
    mailbox += [
        mail("Ann <ann@x.test>"),
        mail("Shop <news@shop.test>", "<https://shop.test/u>"),
        mail("Bank <b@bank.test>", "<mailto:off@bank.test>"),
        mail("Shop Deals <NEWS@shop.test>"),
        mail("Club <c@club.test>", "<https://club.test/u>", post=""),
        mail("Shop <news@shop.test>"),
    ]
    result = tools_matching.list_bulk_senders("newer_than:30d")
    assert [(s.sender, s.messages, s.unsubscribe) for s in result.senders] == [
        ("Shop <news@shop.test>", 3, "one-click"),
        ("Ann <ann@x.test>", 1, "none"),
        ("Bank <b@bank.test>", 1, "mailto"),
        ("Club <c@club.test>", 1, "link"),
    ]
    assert result.capped is False


def test_list_bulk_senders_keeps_a_crafted_sender_to_its_own_mail(mailbox):
    crafted = 'Shop <"a\\" OR in:anywhere"@evil.test>'
    mailbox += [mail(crafted), mail("ann@x.test"), mail("ann@x.test")]
    result = tools_matching.list_bulk_senders("newer_than:30d")
    assert [(s.sender, s.messages) for s in result.senders] == [
        ("ann@x.test", 2),
        (crafted, 1),
    ]


def test_list_bulk_senders_says_when_it_left_senders_out(mailbox, monkeypatch):
    monkeypatch.setattr(tools_matching, "SENDERS", 1)
    monkeypatch.setattr(tools_matching, "AT_ONCE", 1)
    mailbox += [mail("ann@x.test"), mail("bob@x.test")]
    result = tools_matching.list_bulk_senders("newer_than:30d")
    assert [s.sender for s in result.senders] == ["ann@x.test"]
    assert result.capped is True


def test_unsubscribe_posts_the_one_click_request(gmail, mailbox, site, public):
    links = f"<mailto:off@shop.test>, <{site.url}/200//u?id=a%2Fb&x=1>"
    mailbox.append(mail("Shop <news@shop.test>", links))
    (result,) = tools_matching.unsubscribe(["Shop <news@shop.test>"])
    assert (result.sender, result.status, result.error) == (
        "Shop <news@shop.test>",
        200,
        None,
    )
    assert site.seen == [
        ("POST", "/200//u?id=a%2Fb&x=1", b"List-Unsubscribe=One-Click")
    ]
    search = gmail.users().messages().list.call_args.kwargs
    assert search["q"] == "from:news@shop.test -in:spam"
    assert search["includeSpamTrash"] is True


def test_unsubscribe_reports_every_sender_on_its_own(mailbox, site, public):
    mailbox += [
        mail("gone@x.test", f"<{site.url}/404>"),
        mail("moved@x.test", f"<{site.url}/302>"),
        mail("down@x.test", "<https://127.0.0.1:1/u>"),
        mail("odd@x.test", "<https://x.test:port/u>"),
        mail("link@x.test", f"<{site.url}/200>", post=""),
        mail("fine@x.test", f"<{site.url}/202>"),
    ]
    asked = ["gone", "moved", "down", "odd", "link", "fine", "nobody", "fine"]
    results = tools_matching.unsubscribe(
        [f"{a}@x.test" for a in asked] + ["Shop"]
    )
    assert [
        (r.sender, r.status, (r.error or "").partition(":")[0]) for r in results
    ] == [
        ("gone@x.test", 404, "Not accepted"),
        ("moved@x.test", 302, "Not accepted"),
        ("down@x.test", None, "No answer from the sender's server"),
        ("odd@x.test", None, "No answer from the sender's server"),
        ("link@x.test", None, "Refused"),
        ("fine@x.test", 202, ""),
        ("nobody@x.test", None, "Refused"),
        ("Shop", None, "Refused"),
    ]
    assert sorted(path for _, path, _ in site.seen) == ["/202", "/302", "/404"]


def test_unsubscribe_goes_by_the_newest_mail_of_that_very_address(
    mailbox, site, public
):
    mailbox += [
        mail("news+vip@shop.test", f"<{site.url}/200/vip>"),
        mail("news@shop.test"),
        mail("news@shop.test", f"<{site.url}/200/old>"),
    ]
    (result,) = tools_matching.unsubscribe(["news@shop.test"])
    assert "no one-click header" in result.error
    assert site.seen == []


def test_unsubscribe_sends_nothing_to_a_private_network(mailbox, site):
    mailbox.append(mail("news@shop.test", f"<{site.url}/200>"))
    (result,) = tools_matching.unsubscribe(["news@shop.test"])
    assert (result.status, site.seen) == (None, [])
    assert "private network" in result.error
