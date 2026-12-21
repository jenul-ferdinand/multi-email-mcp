"""Tools that count and change every message a search matches."""

from collections import Counter
from typing import Annotated

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from multi_email_mcp.gmail import auth, parsing
from multi_email_mcp.gmail.models import (
    Changed,
    Matching,
    SenderCount,
    SenderCounts,
)
from multi_email_mcp.shared.registry import changes, reads

CAP = 20000
PAGE = 500
GETS_PER_BATCH = 50
IDS_PER_MODIFY = 1000

Query = Annotated[str, Field(min_length=1)]


def _ids(query, include_spam_trash):
    """Ids of the messages a search matches, stopping once past CAP."""
    messages = auth.client().users().messages()
    ids, token = [], None
    while len(ids) <= CAP:
        page = auth.call(
            messages.list(
                userId="me",
                q=query,
                maxResults=PAGE,
                pageToken=token,
                includeSpamTrash=include_spam_trash,
            )
        )
        ids += [m["id"] for m in page.get("messages", [])]
        token = page.get("nextPageToken")
        if not token:
            break
    return ids


@reads
def count_matching(query: Query, include_spam_trash: bool = False) -> Matching:
    """Count the messages a Gmail search matches.

    This counts messages, not threads, and is exact where the estimate of
    search_threads is not. Pass the count to modify_matching as expected.
    Counting stops past 20,000, with capped set.
    """
    found = len(_ids(query, include_spam_trash))
    return Matching(messages=min(found, CAP), capped=found > CAP)


@reads
def count_senders(
    query: Query,
    max_messages: Annotated[int, Field(ge=1, le=PAGE)] = PAGE,
    page_token: str = "",
    include_spam_trash: bool = False,
) -> SenderCounts:
    """Count who sent the messages a Gmail search matches, newest first.

    One call looks at up to 500 messages and returns each From header with
    how many of them carry it, most frequent first. Use it to see what a
    search would catch before modify_matching. next_page_token continues
    with older messages.
    """
    gmail = auth.client()
    messages = gmail.users().messages()
    page = auth.call(
        messages.list(
            userId="me",
            q=query,
            maxResults=max_messages,
            pageToken=page_token or None,
            includeSpamTrash=include_spam_trash,
        )
    )
    ids = [m["id"] for m in page.get("messages", [])]
    senders = Counter()
    for start in range(0, len(ids), GETS_PER_BATCH):
        loaded = auth.call_many(
            gmail,
            {
                mid: lambda mid=mid: messages.get(
                    userId="me",
                    id=mid,
                    format="metadata",
                    metadataHeaders=["From"],
                )
                for mid in ids[start : start + GETS_PER_BATCH]
            },
        )
        senders.update(
            parsing.headers(m).get("from", "") for m in loaded.values()
        )
    return SenderCounts(
        messages=sum(senders.values()),
        senders=[
            SenderCount(sender=sender, messages=count)
            for sender, count in senders.most_common()
        ],
        next_page_token=page.get("nextPageToken"),
    )


@changes
def modify_matching(
    query: Query,
    expected: Annotated[int, Field(ge=1)],
    add_label_ids: list[str] | None = None,
    remove_label_ids: list[str] | None = None,
    include_spam_trash: bool = False,
) -> Changed:
    """Add or remove labels on every message a Gmail search matches.

    Run count_matching with the same query first and pass its count as
    expected: if the count differs by then, nothing is changed. Trash: add
    TRASH, which Gmail empties after 30 days. Archive: remove INBOX. Mark
    read: remove UNREAD. To undo, search for what was changed and reverse
    the labels. Trashing also takes a message out of the inbox, so to undo
    it search in:trash with include_spam_trash, remove TRASH and add INBOX.
    A search that matches more than 20,000 messages is refused.
    """
    if not add_label_ids and not remove_label_ids:
        raise ToolError("Give a label to add or to remove.")
    ids = _ids(query, include_spam_trash)
    if len(ids) > CAP:
        raise ToolError(
            f"More than {CAP} messages match: narrow the search, "
            "with before: and after: dates for one."
        )
    if len(ids) != expected:
        raise ToolError(
            f"{len(ids)} messages match, not {expected}: nothing was changed."
        )
    messages = auth.client().users().messages()
    for start in range(0, len(ids), IDS_PER_MODIFY):
        try:
            auth.call(
                messages.batchModify(
                    userId="me",
                    body={
                        "ids": ids[start : start + IDS_PER_MODIFY],
                        "addLabelIds": add_label_ids or [],
                        "removeLabelIds": remove_label_ids or [],
                    },
                )
            )
        except ToolError as e:
            raise ToolError(
                f"{e}. {start} of {len(ids)} messages were changed before it."
            ) from e
    return Changed(messages=len(ids))
