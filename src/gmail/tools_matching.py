"""Tools that count and change every message a search matches.

The last two list who sends the bulk mail and unsubscribe from it.
"""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPException, HTTPSConnection
from ipaddress import ip_address
from typing import Annotated
from urllib.parse import urlsplit

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from multi_email_mcp.gmail import auth, parsing
from multi_email_mcp.gmail.models import (
    BulkSender,
    BulkSenders,
    Changed,
    Matching,
    SenderCount,
    SenderCounts,
    Unsubscribed,
)
from multi_email_mcp.shared.registry import changes, permanent, reads

CAP = 20000
PAGE = 500
GETS_PER_BATCH = 50
IDS_PER_MODIFY = 1000
SENDERS = 100
AT_ONCE = 10
TIMEOUT = 30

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


def _sender_headers(gmail, message_id):
    """The headers that say who sent a message and how to unsubscribe."""
    return parsing.headers(
        auth.call(
            gmail.users()
            .messages()
            .get(
                userId="me",
                id=message_id,
                format="metadata",
                metadataHeaders=[
                    "From",
                    "List-Unsubscribe",
                    "List-Unsubscribe-Post",
                ],
            )
        )
    )


@reads
def list_bulk_senders(
    query: Query, include_spam_trash: bool = False
) -> BulkSenders:
    """List who sends bulk mail, and how to unsubscribe from each sender.

    query picks the mail and the dates, such as category:promotions
    newer_than:30d. Each row is one address and how many of the matching
    messages it sent, most first; mail from name+tag@x can count towards
    name@x. unsubscribe is what the newest of those messages offers:
    one-click works with the unsubscribe tool, link and mailto are for the
    user to do by hand, and none means it offers no way, like mail from a
    person. One call stops at about 100 senders, those with the newest mail,
    and sets capped if there are more.
    """
    gmail = auth.client()

    def look(message_id):
        """One message's headers, and the ids of all matches from its sender.

        Google allows 300 header reads a minute, and a search costs a quarter
        of one. So one message is read per sender, and a search counts the
        rest.
        """
        h = _sender_headers(gmail, message_id)
        address = parsing.address(h.get("from", ""))
        ids = []
        if address:
            ids = _ids(f"({query}) from:{address}", include_spam_trash)
        return h, {message_id, *ids}

    found = _ids(query, include_spam_trash)
    left, rows = found[:CAP], {}
    with ThreadPoolExecutor(AT_ONCE) as pool:
        while left and len(rows) < SENDERS:
            for h, theirs in pool.map(look, left[:AT_ONCE]):
                rest = [mid for mid in left if mid not in theirs]
                if len(rest) == len(left):
                    continue
                sender = h.get("from", "")
                row = rows.setdefault(
                    parsing.address(sender) or sender,
                    BulkSender(
                        sender=sender,
                        messages=0,
                        unsubscribe=parsing.list_unsubscribe(h)[0],
                    ),
                )
                row.messages += len(left) - len(rest)
                left = rest
    return BulkSenders(
        senders=sorted(rows.values(), key=lambda row: -row.messages),
        capped=bool(left) or len(found) > CAP,
    )


def _one_click(gmail, sender):
    """The one-click address in the newest message from a sender.

    A search for a@x also finds a+tag@x, so the From header has to agree.
    """
    wanted = parsing.address(sender)
    if not wanted:
        raise ToolError("Refused: there is no email address in it.")
    page = auth.call(
        gmail.users()
        .messages()
        .list(
            userId="me",
            q=f"from:{wanted} -in:spam",
            maxResults=10,
            includeSpamTrash=True,
        )
    )
    for m in page.get("messages", []):
        h = _sender_headers(gmail, m["id"])
        if parsing.address(h.get("from", "")) == wanted:
            way, link = parsing.list_unsubscribe(h)
            if link:
                return link
            raise ToolError(
                "Refused: its newest message has no one-click header "
                f"(it offers: {way})."
            )
    raise ToolError("Refused: no message from this address outside Spam.")


def _post(link):
    """Send the RFC 8058 request to a one-click address; return the status.

    The address comes from mail, so it could name a machine on this network:
    nothing is sent unless the connection reached a public one. http.client
    follows no redirect and adds no cookie or password.
    """
    url = urlsplit(link)
    target = (url.path or "/") + (f"?{url.query}" if url.query else "")
    connection = HTTPSConnection(url.hostname or "", url.port, timeout=TIMEOUT)
    with closing(connection):
        connection.connect()
        if not ip_address(connection.sock.getpeername()[0]).is_global:
            raise ToolError(
                "Refused: its one-click address is on a private network."
            )
        connection.request(
            "POST",
            target,
            "List-Unsubscribe=One-Click",
            {
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "multi-email-mcp",
            },
        )
        return connection.getresponse().status


def _unsubscribe(gmail, sender):
    """Unsubscribe from one sender and report a failure as its result.

    Raising would lose the results of the senders already done.
    """
    try:
        status = _post(_one_click(gmail, sender))
    except ToolError as e:
        return Unsubscribed(sender=sender, error=str(e))
    except (OSError, HTTPException, ValueError) as e:
        return Unsubscribed(
            sender=sender, error=f"No answer from the sender's server: {e}"
        )
    error = None
    if not 200 <= status < 300:
        error = f"Not accepted: the sender's server answered {status}."
    return Unsubscribed(sender=sender, status=status, error=error)


@permanent
def unsubscribe(
    senders: Annotated[list[str], Field(min_length=1, max_length=50)],
) -> list[Unsubscribed]:
    """Unsubscribe from the bulk mail of these senders.

    This cannot be undone, so only call it when the user asked to
    unsubscribe from these senders. Give each one as list_bulk_senders
    returned it, or as a bare address. The one-click request (RFC 8058) goes
    to the web address in the headers of the sender's newest message, in
    Trash too but never in Spam. A sender whose newest message has no
    one-click header is refused: this opens no links and sends no mail.
    There is one result per sender, and a result without an error was
    accepted. It covers the list that message came from, and mail already on
    its way can still arrive for a few days.
    """
    gmail = auth.client()
    with ThreadPoolExecutor(AT_ONCE) as pool:
        return list(
            pool.map(
                lambda sender: _unsubscribe(gmail, sender),
                dict.fromkeys(senders),
            )
        )
