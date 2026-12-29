"""The filter tools against a faked Gmail client."""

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
