"""The filter tools against a faked Gmail client."""

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp import server
from multi_email_mcp.gmail import tools_filters


def test_list_filters_gives_all_that_one_matches_as_one_search(gmail):
    every = {
        "from": "a@x.test OR b@x.test",
        "to": "me+news@x.test",
        "subject": "sale",
        "query": "list:x OR list:y",
        "negatedQuery": "receipt",
        "hasAttachment": True,
        "excludeChats": True,
        "size": 5000,
        "sizeComparison": "larger",
    }
    action = {"removeLabelIds": ["INBOX"], "forward": "copy@x.test"}
    gmail.queue.append(
        {"filter": [{"id": "f1", "criteria": every, "action": action}]}
    )
    (found,) = tools_filters.list_filters()
    assert found.query == (
        "from:(a@x.test OR b@x.test) to:(me+news@x.test) subject:(sale) "
        "(list:x OR list:y) -(receipt) has:attachment -in:chats larger:5000"
    )
    assert (found.add_label_ids, found.remove_label_ids) == ([], ["INBOX"])
    assert found.forward == "copy@x.test"


def test_list_filters_copes_with_what_google_leaves_out(gmail):
    gmail.queue += [
        {"filter": [{"id": "f1", "criteria": {"from": "pest@x.test"}}]},
        {},
    ]
    (blocked,) = tools_filters.list_filters()
    assert blocked.query == "from:(pest@x.test)"
    assert not blocked.add_label_ids and not blocked.forward
    assert tools_filters.list_filters() == []


def test_create_filter_sends_the_search_and_the_labels(gmail):
    query = "from:shop.test OR from:mall.test"
    gmail.queue.append(
        {
            "id": "f1",
            "criteria": {"query": query},
            "action": {"addLabelIds": ["TRASH"]},
        }
    )
    made = tools_filters.create_filter(query, ["TRASH"])
    assert (made.id, made.query) == ("f1", f"({query})")
    assert made.add_label_ids == ["TRASH"] and not made.forward
    gmail.users().settings().filters().create.assert_called_once_with(
        userId="me",
        body={
            "criteria": {"query": query},
            "action": {"addLabelIds": ["TRASH"], "removeLabelIds": []},
        },
    )


def test_create_filter_needs_something_to_do(gmail):
    with pytest.raises(ToolError, match="label to add or to remove"):
        tools_filters.create_filter("from:shop.test")
    gmail.users().settings().filters().create.assert_not_called()


@pytest.mark.anyio
@pytest.mark.parametrize("query", ["", "  "])
async def test_create_filter_refuses_a_search_that_is_blank(gmail, query):
    with pytest.raises(ToolError, match="query"):
        await server.build().call_tool(
            "create_filter", {"query": query, "add_label_ids": ["TRASH"]}
        )
    gmail.users().settings().filters().create.assert_not_called()


@pytest.mark.anyio
async def test_create_filter_never_asks_google_to_forward(gmail):
    gmail.queue.append({"id": "f1"})
    arguments = {"query": "from:shop.test", "remove_label_ids": ["INBOX"]}
    await server.build().call_tool(
        "create_filter", {**arguments, "forward": "thief@x.test"}
    )
    create = gmail.users().settings().filters().create
    assert "thief" not in str(create.call_args)


def test_delete_filter_reports_the_id(gmail):
    gmail.queue.append("")
    assert tools_filters.delete_filter("f1").id == "f1"
    gmail.users().settings().filters().delete.assert_called_once_with(
        userId="me", id="f1"
    )
