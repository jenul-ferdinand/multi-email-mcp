"""The tools that work on everything a search matches, with Gmail faked."""

import re
import threading
import time
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp import server
from multi_email_mcp.gmail import auth, tools_matching


def mail(sender, links="", post="List-Unsubscribe=One-Click", age=None):
    """One message, and how many days old it is."""
    values = {"From": sender}
    if links:
        values |= {"List-Unsubscribe": links, "List-Unsubscribe-Post": post}
    headers = [{"name": n, "value": v} for n, v in values.items()]
    return {"age": age, "payload": {"headers": headers}}


@pytest.fixture
def mailbox(gmail, monkeypatch):
    """A list of mail, newest first, that Gmail's searches and reads answer.

    A message is a day older than the one before it unless it has an age,
    and None is one that Gmail lists but does not return. As in Gmail,
    from:a@x also finds a+tag@x and an empty from: finds all. after: and
    before: leave out the very second they name.
    """
    box, now = [], int(time.time())
    monkeypatch.setattr(tools_matching.time, "time", lambda: now)

    def date(i):
        age = box[i] and box[i]["age"]
        return now - tools_matching.DAY * (i if age is None else age)

    def fits(i, wanted):
        sender = box[i]["payload"]["headers"][0]["value"].lower()
        name, _, domain = wanted.partition("@")
        return wanted in sender or (
            f"{name}+" in sender and f"@{domain}" in sender
        )

    def listing(q, maxResults, pageToken=None, **_):
        terms = dict(re.findall(r"(from|after|before):(\S*)", q))
        found = [
            {"id": str(i)}
            for i in range(len(box))
            if float(terms.get("after", "-inf")) < date(i)
            and date(i) < float(terms.get("before", "inf"))
            and (not terms.get("from") or box[i] and fits(i, terms["from"]))
        ]
        start = int(pageToken or 0)
        end = start + maxResults
        more = {"nextPageToken": str(end)} if len(found) > end else {}
        return {"messages": found[start:end], **more}

    def read(id, **_):
        i = int(id)
        return box[i] and {"internalDate": str(date(i) * 1000), **box[i]}

    def call_many(_, requests):
        answers = {key: request() for key, request in requests.items()}
        return {key: answer for key, answer in answers.items() if answer}

    messages = gmail.users.return_value.messages.return_value
    messages.list.side_effect = listing
    messages.get.side_effect = read
    monkeypatch.setattr(auth, "call", lambda request: request)
    monkeypatch.setattr(auth, "call_many", call_many)
    return box


def batch_modify(gmail):
    return gmail.users.return_value.messages.return_value.batchModify


def searches(gmail):
    calls = gmail.users.return_value.messages.return_value.list.call_args_list
    return [call.kwargs["q"] for call in calls]


def test_count_matching_asks_once_when_one_page_holds_it_all(gmail, mailbox):
    mailbox += [mail("a@x.test")] * 500
    result = tools_matching.count_matching("category:promotions")
    assert (result.messages, result.capped) == (500, False)
    assert searches(gmail) == ["category:promotions"]


def test_a_long_search_is_split_by_date_and_finds_each_message_once(
    gmail, mailbox, monkeypatch
):
    monkeypatch.setattr(tools_matching, "PAGE", 3)
    ages = [-30, 0, 1, 10, 10, 10, 10, 40, 41, 90, 400, 3610, 3611, 20000]
    mailbox += [mail("a@x.test", age=age) for age in ages]
    tools_matching.modify_matching("a OR b", 14, add_label_ids=["TRASH"])
    (change,) = batch_modify(gmail).call_args_list
    assert change.kwargs["body"]["ids"] == [str(n) for n in range(14)]
    whole, *parts = searches(gmail)
    assert whole == "a OR b" and len(set(parts)) == auth.BATCH
    assert all(part.endswith(" (a OR b)") for part in parts)


def test_a_query_that_dates_would_change_is_read_page_after_page(
    gmail, mailbox, monkeypatch
):
    monkeypatch.setattr(tools_matching, "PAGE", 3)
    mailbox += [mail("a@x.test")] * 8
    messages = gmail.users().messages()
    listing = messages.list.side_effect
    messages.list.side_effect = lambda q, **rest: (
        listing(q, **rest) if q == 'an "odd one' else {"messages": []}
    )
    assert tools_matching.count_matching('an "odd one').messages == 8


def test_a_search_gmail_does_not_finish_is_an_error_and_not_a_count(
    gmail, mailbox, monkeypatch
):
    monkeypatch.setattr(tools_matching, "PAGE", 3)
    monkeypatch.setattr(auth, "call_many", lambda gmail, requests: {})
    mailbox += [mail("a@x.test")] * 4
    with pytest.raises(ToolError, match="did not answer the whole search"):
        tools_matching.modify_matching("shop", 3, add_label_ids=["TRASH"])
    batch_modify(gmail).assert_not_called()


def test_count_matching_stops_past_the_cap(mailbox, monkeypatch):
    monkeypatch.setattr(tools_matching, "CAP", 4)
    monkeypatch.setattr(tools_matching, "PAGE", 3)
    mailbox += [mail("a@x.test")] * 40
    result = tools_matching.count_matching("shop")
    assert (result.messages, result.capped) == (4, True)


def test_a_search_past_the_cap_leaves_no_gap_in_the_newest(
    mailbox, monkeypatch
):
    monkeypatch.setattr(tools_matching, "CAP", 12)
    monkeypatch.setattr(tools_matching, "PAGE", 3)
    mailbox += [mail("a@x.test")] * 400
    ids = tools_matching._ids("shop", False)
    assert len(ids) > 12
    assert ids == [str(n) for n in range(len(ids))]


def test_count_senders_reads_one_message_per_sender(
    gmail, mailbox, monkeypatch
):
    monkeypatch.setattr(auth, "BATCH", 1)
    mailbox += [
        mail("Bank <b@bank.test>"),
        mail("Shop <a@shop.test>"),
        mail("Shop Deals <A@shop.test>"),
        mail("no address"),
        mail("Shop <a@shop.test>"),
        mail("older@x.test"),
    ]
    result = tools_matching.count_senders("in:inbox", max_messages=5)
    assert [(s.sender, s.messages) for s in result.senders] == [
        ("Shop <a@shop.test>", 3),
        ("Bank <b@bank.test>", 1),
        ("no address", 1),
    ]
    assert result.messages == 5 and result.next_page_token == "5"
    assert gmail.users().messages().get.call_count == 3


def test_count_senders_leaves_out_a_message_it_cannot_read(mailbox):
    mailbox += [mail("a@x.test"), None, mail("a@x.test")]
    result = tools_matching.count_senders("in:inbox")
    assert result.messages == 2
    assert [s.messages for s in result.senders] == [2]


def test_a_sender_with_more_than_a_page_is_counted_to_the_end(
    gmail, mailbox, monkeypatch
):
    monkeypatch.setattr(auth, "BATCH", 2)
    monkeypatch.setattr(tools_matching, "PAGE", 2)
    monkeypatch.setattr(tools_matching, "SENDERS", 1)
    mailbox += [mail("a@x.test")] * 7 + [mail("b@x.test")]
    result = tools_matching.list_bulk_senders("shop")
    assert [s.messages for s in result.senders] == [7]
    assert result.capped
    assert gmail.users().messages().get.call_count == 2


def test_count_senders_does_not_read_on_past_the_messages_it_counts(
    gmail, mailbox
):
    mailbox += [mail("a@x.test")] * 1200
    result = tools_matching.count_senders("shop", max_messages=100)
    assert [s.messages for s in result.senders] == [100]
    assert len(searches(gmail)) == 2


def test_modify_matching_changes_nothing_when_the_count_differs(gmail, mailbox):
    mailbox += [mail("a@x.test")] * 3
    with pytest.raises(ToolError, match="3 messages match, not 2"):
        tools_matching.modify_matching("shop", 2, add_label_ids=["TRASH"])
    batch_modify(gmail).assert_not_called()


def test_modify_matching_refuses_more_than_the_cap(gmail, mailbox, monkeypatch):
    monkeypatch.setattr(tools_matching, "CAP", 4)
    mailbox += [mail("a@x.test")] * 6
    with pytest.raises(ToolError, match="More than 4 messages"):
        tools_matching.modify_matching("shop", 6, add_label_ids=["TRASH"])
    batch_modify(gmail).assert_not_called()


def test_modify_matching_needs_a_label(gmail):
    with pytest.raises(ToolError, match="label"):
        tools_matching.modify_matching("shop", 1)
    assert gmail.retries == []


def test_modify_matching_sends_the_ids_a_thousand_at_a_time(gmail, mailbox):
    mailbox += [mail("a@x.test")] * 1200
    result = tools_matching.modify_matching(
        "category:promotions", 1200, remove_label_ids=["INBOX"]
    )
    bodies = [c.kwargs["body"] for c in batch_modify(gmail).call_args_list]
    assert [len(body["ids"]) for body in bodies] == [1000, 200]
    assert bodies[1]["ids"][0] == "1000"
    assert bodies[0]["addLabelIds"] == []
    assert bodies[0]["removeLabelIds"] == ["INBOX"]
    assert result.messages == 1200


def test_modify_matching_says_how_far_it_got_when_gmail_fails(gmail, mailbox):
    mailbox += [mail("a@x.test")] * 1001
    batch_modify(gmail).side_effect = [
        "",
        ToolError("Gmail API error 429: slow down"),
    ]
    with pytest.raises(ToolError, match="1000 of 1001 messages were changed"):
        tools_matching.modify_matching("shop", 1001, add_label_ids=["TRASH"])


def test_modify_messages_changes_only_the_messages_it_is_given(gmail):
    gmail.queue.append("")
    result = tools_matching.modify_messages(
        ["m2", "m1", "m2"], ["Label_1"], ["INBOX"]
    )
    assert result.messages == 2
    batch_modify(gmail).assert_called_once_with(
        userId="me",
        body={
            "ids": ["m2", "m1"],
            "addLabelIds": ["Label_1"],
            "removeLabelIds": ["INBOX"],
        },
    )


def test_modify_messages_needs_a_label(gmail):
    with pytest.raises(ToolError, match="label"):
        tools_matching.modify_messages(["m1"])
    assert gmail.retries == []


def test_modify_messages_says_that_a_refused_change_did_nothing(gmail):
    gmail.queue.append(ToolError("Gmail API error 400: Invalid label: Tax"))
    with pytest.raises(ToolError, match="Invalid label: Tax. 0 of 2 messages"):
        tools_matching.modify_messages(["m1", "m2"], ["Tax"])


@pytest.mark.anyio
@pytest.mark.parametrize("ids", [[], ["m1"] * 1001])
async def test_modify_messages_takes_one_to_a_thousand_ids(gmail, ids):
    asked = {"message_ids": ids, "remove_label_ids": ["INBOX"]}
    with pytest.raises(ToolError, match="message_ids"):
        await server.build().call_tool("modify_messages", asked)
    assert gmail.retries == []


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
    monkeypatch.setattr(auth, "BATCH", 1)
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
