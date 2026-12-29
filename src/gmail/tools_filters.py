"""Tools for Gmail's filters, which act on new mail as it arrives."""

from typing import Annotated

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from multi_email_mcp.gmail import auth
from multi_email_mcp.gmail.models import Deleted, Filter
from multi_email_mcp.shared.registry import permanent, reads

CRITERIA = {
    "from": "from:({})",
    "to": "to:({})",
    "subject": "subject:({})",
    "query": "({})",
    "negatedQuery": "-({})",
    "hasAttachment": "has:attachment",
    "excludeChats": "-in:chats",
}


def _filter(x):
    """One of Google's filters, with all that it matches as one search."""
    criteria, action = x.get("criteria", {}), x.get("action", {})
    parts = [
        form.format(criteria[name])
        for name, form in CRITERIA.items()
        if criteria.get(name)
    ]
    if criteria.get("size"):
        comparison = criteria.get("sizeComparison", "size")
        parts.append(f"{comparison}:{criteria['size']}")
    return Filter(
        id=x["id"],
        query=" ".join(parts),
        add_label_ids=action.get("addLabelIds", []),
        remove_label_ids=action.get("removeLabelIds", []),
        forward=action.get("forward", ""),
    )


@reads
def list_filters() -> list[Filter]:
    """List the account's Gmail filters, which act on mail as it arrives.

    query is the mail a filter is for, as one Gmail search: pass it to
    count_matching to see how much of the mail already here it fits. A
    filter with no labels and no forward address is not unused. Google does
    not tell what it does, and it may be a sender the user has blocked.
    """
    found = auth.call(
        auth.client().users().settings().filters().list(userId="me")
    )
    return [_filter(x) for x in found.get("filter", [])]


@permanent
def create_filter(
    query: Annotated[str, Field(pattern=r"\S")],
    add_label_ids: list[str] | None = None,
    remove_label_ids: list[str] | None = None,
) -> Filter:
    """Create a Gmail filter, which acts on new mail until it is deleted.

    It goes on working when nobody is looking, so only call this when the
    user asked for this filter. query is a Gmail search, such as
    from:shop.test or subject:invoice has:attachment. Run count_senders with
    it first to see whose mail the filter would catch. Leave out in:, is:,
    label: and dates, which are for mail that is already here.

    Block a sender: add TRASH, which Gmail empties after 30 days. Archive:
    remove INBOX. Mark read: remove UNREAD. Star: add STARRED. Keep out of
    Spam: remove SPAM. Use list_labels for the user's own labels, of which
    a filter can add one.

    Mail that is already here stays as it is: change it with
    modify_matching. Gmail cannot edit a filter, so to change one create the
    new one and delete the old. Forwarding is only set up in Gmail itself.
    """
    if not add_label_ids and not remove_label_ids:
        raise ToolError("Give a label to add or to remove.")
    made = auth.call(
        auth.client()
        .users()
        .settings()
        .filters()
        .create(
            userId="me",
            body={
                "criteria": {"query": query},
                "action": {
                    "addLabelIds": add_label_ids or [],
                    "removeLabelIds": remove_label_ids or [],
                },
            },
        )
    )
    return _filter(made)


@permanent
def delete_filter(filter_id: str) -> Deleted:
    """Delete a Gmail filter for good.

    New mail is no longer caught. What the filter did to earlier mail stays.
    """
    auth.call(
        auth.client()
        .users()
        .settings()
        .filters()
        .delete(userId="me", id=filter_id)
    )
    return Deleted(id=filter_id)
