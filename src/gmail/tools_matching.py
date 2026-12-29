"""Tools that count and change what a search matches, or a list of messages.

The last two list who sends the bulk mail and unsubscribe from it.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPException, HTTPSConnection
from ipaddress import ip_address
from itertools import chain, pairwise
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
DAY = 86400
IDS_PER_MODIFY = 1000
SENDERS = 100
AT_ONCE = 10
TIMEOUT = 30

Query = Annotated[str, Field(min_length=1)]


def _page(gmail, query, include_spam_trash, token=None, size=None):
    """The request for one page of the messages a search matches."""
    return (
        gmail.users()
        .messages()
        .list(
            userId="me",
            q=query,
            maxResults=size or PAGE,
            pageToken=token,
            includeSpamTrash=include_spam_trash,
        )
    )


def _found(page):
    return [m["id"] for m in page.get("messages", [])]


def _by_date(query):
    """A search split by date into one batch of searches, newest first.

    Each covers 20 days more than the one before it, and the last takes all
    that is older than about ten years. They overlap by a second, so that no
    message falls between two.
    """
    now = int(time.time())
    cuts = [now - 10 * DAY * n * n for n in range(1, auth.BATCH)]
    spans = [
        f"after:{cuts[0] - 1}",
        *(f"after:{b - 1} before:{a + 1}" for a, b in pairwise(cuts)),
        f"before:{cuts[-1] + 1}",
    ]
    return [f"{span} ({query})" for span in spans]


def _ids(query, include_spam_trash):
    """Ids of the messages a search matches, newest first, up to past CAP.

    A page takes Google half a second and names the page after it, so a
    search longer than one page is split by date and its parts are read side
    by side. A stray quote or bracket in a query could mean something else
    with dates around it. So the parts have to begin with the page the whole
    search began with, or it is read page after page instead.
    """
    gmail = auth.client()

    def read(*searches):
        ids, found = [[] for _ in searches], {}
        left = dict.fromkeys(range(len(searches)))
        while left and len(found) <= CAP:
            pages = auth.call_many(
                gmail,
                {
                    str(n): lambda n=n, token=token: _page(
                        gmail, searches[n], include_spam_trash, token
                    )
                    for n, token in left.items()
                },
            )
            if len(pages) < len(left):
                raise ToolError(
                    "Gmail did not answer the whole search. Try again in a "
                    "minute."
                )
            for n in left:
                ids[n] += _found(pages[str(n)])
            left = {
                n: pages[str(n)]["nextPageToken"]
                for n in left
                if pages[str(n)].get("nextPageToken")
            }
            # What is older than an unfinished part would leave a gap.
            whole = min(left, default=len(ids)) + 1
            found = dict.fromkeys(chain(*ids[:whole]))
        return list(found)

    page = auth.call(_page(gmail, query, include_spam_trash))
    first = _found(page)
    if not page.get("nextPageToken"):
        return first
    ids = read(*_by_date(query))
    return ids if ids[: len(first)] == first else read(query)


@reads
def count_matching(query: Query, include_spam_trash: bool = False) -> Matching:
    """Count the messages a Gmail search matches.

    This counts messages, not threads, and is exact where the estimate of
    search_threads is not. Pass the count to modify_matching as expected.
    Counting stops past 20,000, with capped set.
    """
    found = len(_ids(query, include_spam_trash))
    return Matching(messages=min(found, CAP), capped=found > CAP)


def _headers(gmail, message_id):
    """The request for who sent a message and how to unsubscribe from it."""
    return (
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


def _senders(query, ids, include_spam_trash, enough=CAP):
    """Who sent the messages a search matches, the most mail first.

    Returns the headers of each sender's newest message and how many of ids,
    given newest first, are theirs. Google allows 300 header reads a minute,
    and a search costs a quarter of one. So one message is read per sender,
    and a search from its date back finds the rest. It stops once it has
    enough senders, and leaves out a message it could not read.
    """
    gmail = auth.client()
    wanted, left, senders = set(ids), dict.fromkeys(ids), {}
    while left and len(senders) < enough:
        some = list(left)[: auth.BATCH]
        for mid in some:
            del left[mid]
        read = auth.call_many(
            gmail, {mid: lambda mid=mid: _headers(gmail, mid) for mid in some}
        )
        searches = {}
        for m in (read[mid] for mid in some if mid in read):
            h = parsing.headers(m)
            sender = h.get("from", "")
            address = parsing.address(sender)
            senders.setdefault(address or sender, [h, 0])[1] += 1
            if address and left:
                before = int(m.get("internalDate", 0)) // 1000 + 1
                search = f"from:{address} before:{before} ({query})"
                searches.setdefault(address, (search, None))
        while searches:
            asked, searches = searches, {}
            pages = auth.call_many(
                gmail,
                {
                    address: lambda search=search, token=token: _page(
                        gmail, search, include_spam_trash, token
                    )
                    for address, (search, token) in asked.items()
                },
            )
            for address, page in pages.items():
                found = _found(page)
                for mid in left.keys() & found:
                    del left[mid]
                    senders[address][1] += 1
                # They come newest first, so past the last of ids is the end.
                token = page.get("nextPageToken")
                if token and wanted.issuperset(found[-1:]):
                    searches[address] = asked[address][0], token
    return sorted(senders.values(), key=lambda row: -row[1])


@reads
def count_senders(
    query: Query,
    max_messages: Annotated[int, Field(ge=1, le=PAGE)] = PAGE,
    page_token: str = "",
    include_spam_trash: bool = False,
) -> SenderCounts:
    """Count who sent the messages a Gmail search matches, newest first.

    One call looks at up to 500 messages and returns each address with how
    many of them it sent, most first; mail from name+tag@x can count towards
    name@x. Use it to see what a search would catch before modify_matching.
    next_page_token continues with older messages.
    """
    page = auth.call(
        _page(
            auth.client(),
            query,
            include_spam_trash,
            page_token or None,
            max_messages,
        )
    )
    rows = _senders(query, _found(page), include_spam_trash)
    return SenderCounts(
        messages=sum(count for _, count in rows),
        senders=[
            SenderCount(sender=h.get("from", ""), messages=count)
            for h, count in rows
        ],
        next_page_token=page.get("nextPageToken"),
    )


def _labels(add, remove):
    """The label part of a change, refusing one with no label in it."""
    if not add and not remove:
        raise ToolError("Give a label to add or to remove.")
    return {"addLabelIds": add or [], "removeLabelIds": remove or []}


def _relabel(ids, labels):
    """Change the labels of messages by id, a thousand to a request."""
    messages = auth.client().users().messages()
    for start in range(0, len(ids), IDS_PER_MODIFY):
        some = ids[start : start + IDS_PER_MODIFY]
        try:
            auth.call(
                messages.batchModify(userId="me", body={"ids": some, **labels})
            )
        except ToolError as e:
            raise ToolError(
                f"{e}. {start} of {len(ids)} messages were changed before it."
            ) from e
    return Changed(messages=len(ids))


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
    labels = _labels(add_label_ids, remove_label_ids)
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
    return _relabel(ids, labels)


@changes
def modify_messages(
    message_ids: Annotated[
        list[str], Field(min_length=1, max_length=IDS_PER_MODIFY)
    ],
    add_label_ids: list[str] | None = None,
    remove_label_ids: list[str] | None = None,
) -> Changed:
    """Add or remove labels on up to 1,000 messages picked by id.

    Give the message_ids that search_threads lists, or the ids of single
    messages. The id of a thread stands for its first message only. An id
    that is not in this mailbox is skipped with no error, and the count
    returned includes it. Archive: remove INBOX. Mark read: remove UNREAD.
    Trash: add TRASH, which Gmail empties after 30 days. To undo, reverse
    the labels on the same ids. Trashing also takes a message out of the
    inbox, so to undo it remove TRASH and add INBOX.
    """
    labels = _labels(add_label_ids, remove_label_ids)
    return _relabel(list(dict.fromkeys(message_ids)), labels)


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
    found = _ids(query, include_spam_trash)
    rows = _senders(query, found[:CAP], include_spam_trash, SENDERS)
    return BulkSenders(
        senders=[
            BulkSender(
                sender=h.get("from", ""),
                messages=count,
                unsubscribe=parsing.list_unsubscribe(h)[0],
            )
            for h, count in rows
        ],
        capped=sum(count for _, count in rows) < len(found),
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
        h = parsing.headers(auth.call(_headers(gmail, m["id"])))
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
