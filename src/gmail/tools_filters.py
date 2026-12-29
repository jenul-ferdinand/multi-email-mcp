"""Tools for Gmail's filters, which act on new mail as it arrives."""

from multi_email_mcp.gmail import auth
from multi_email_mcp.gmail.models import Filter
from multi_email_mcp.shared.registry import reads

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
