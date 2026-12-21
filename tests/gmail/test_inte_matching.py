"""The tools that work on everything a search matches, with Gmail faked."""

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp.gmail import tools_matching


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
