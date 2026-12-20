"""Tools that list labels and change them on threads."""

from multi_email_mcp import auth
from multi_email_mcp.models import (
    Label,
    ThreadLabels,
)
from multi_email_mcp.registry import tool


@tool
def list_labels() -> list[Label]:
    """List every label with its id, name and type.

    Label ids are what modify_thread_labels takes.
    """
    labels = auth.call(auth.client().users().labels().list(userId="me")).get(
        "labels", []
    )
    return sorted(
        (
            Label(id=x["id"], name=x["name"], type=x.get("type", ""))
            for x in labels
        ),
        key=lambda x: x.name,
    )


@tool
def modify_thread_labels(
    thread_id: str,
    add_label_ids: list[str] | None = None,
    remove_label_ids: list[str] | None = None,
) -> ThreadLabels:
    """Add or remove labels on every message of a thread.

    Archive: remove INBOX. Mark read: remove UNREAD. Star: add STARRED.
    Use list_labels for custom label ids.
    """
    t = auth.call(
        auth.client()
        .users()
        .threads()
        .modify(
            userId="me",
            id=thread_id,
            body={
                "addLabelIds": add_label_ids or [],
                "removeLabelIds": remove_label_ids or [],
            },
        )
    )
    return ThreadLabels(
        id=t["id"],
        label_ids=sorted(
            {
                label
                for m in t.get("messages", [])
                for label in m.get("labelIds", [])
            }
        ),
    )
