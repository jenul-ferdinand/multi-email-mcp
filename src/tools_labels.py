"""Tools that list labels and change them on threads."""

from multi_email_mcp import auth
from multi_email_mcp.models import (
    Deleted,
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


@tool
def create_label(name: str) -> Label:
    """Create a label.

    Use a slash for a nested label, such as Bills/2026. Gmail shows it under
    Bills once a label named Bills exists.
    """
    made = auth.call(
        auth.client()
        .users()
        .labels()
        .create(
            userId="me",
            body={
                "name": name,
                "labelListVisibility": "labelShow",
                "messageListVisibility": "show",
            },
        )
    )
    return Label(
        id=made["id"], name=made["name"], type=made.get("type", "user")
    )


@tool
def update_label(label_id: str, name: str) -> Label:
    """Rename a label. Messages that carry it keep it."""
    changed = auth.call(
        auth.client()
        .users()
        .labels()
        .patch(userId="me", id=label_id, body={"name": name})
    )
    return Label(
        id=changed["id"], name=changed["name"], type=changed.get("type", "user")
    )


@tool
def delete_label(label_id: str) -> Deleted:
    """Delete a label for good.

    The label comes off every message that carried it. The messages stay.
    """
    auth.call(auth.client().users().labels().delete(userId="me", id=label_id))
    return Deleted(id=label_id)
