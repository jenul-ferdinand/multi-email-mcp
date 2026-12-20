"""Tools that list labels and change them on threads."""

from typing import Literal

from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp import auth
from multi_email_mcp.models import (
    Deleted,
    Label,
    ThreadLabels,
)
from multi_email_mcp.registry import tool

COLORS = {
    "black": ("#000000", "#ffffff"),
    "dark_gray": ("#434343", "#ffffff"),
    "gray": ("#666666", "#ffffff"),
    "light_gray": ("#cccccc", "#000000"),
    "white": ("#ffffff", "#000000"),
    "red": ("#fb4c2f", "#ffffff"),
    "orange": ("#ffad47", "#000000"),
    "yellow": ("#fad165", "#000000"),
    "green": ("#16a765", "#ffffff"),
    "mint": ("#43d692", "#000000"),
    "teal": ("#2da2bb", "#ffffff"),
    "blue": ("#4a86e8", "#ffffff"),
    "purple": ("#a479e2", "#ffffff"),
    "pink": ("#f691b2", "#000000"),
    "dark_red": ("#822111", "#ffffff"),
    "dark_orange": ("#a46a21", "#ffffff"),
    "dark_green": ("#076239", "#ffffff"),
    "dark_blue": ("#1c4587", "#ffffff"),
    "dark_purple": ("#41236d", "#ffffff"),
    "dark_pink": ("#83334c", "#ffffff"),
    "brown": ("#7a4706", "#ffffff"),
}
Color = Literal[
    "black",
    "dark_gray",
    "gray",
    "light_gray",
    "white",
    "red",
    "orange",
    "yellow",
    "green",
    "mint",
    "teal",
    "blue",
    "purple",
    "pink",
    "dark_red",
    "dark_orange",
    "dark_green",
    "dark_blue",
    "dark_purple",
    "dark_pink",
    "brown",
]
Listed = Literal["show", "show_if_unread", "hide"]
LISTED = {
    "show": "labelShow",
    "show_if_unread": "labelShowIfUnread",
    "hide": "labelHide",
}


def _label(x):
    return Label(
        id=x["id"],
        name=x["name"],
        type=x.get("type", "user"),
        color=x.get("color", {}).get("backgroundColor", ""),
    )


def _settings(color, in_label_list, in_message_list):
    """The colour and visibility fields of a label body that were given."""
    body = {}
    if color:
        background, text = COLORS[color]
        body["color"] = {"backgroundColor": background, "textColor": text}
    if in_label_list:
        body["labelListVisibility"] = LISTED[in_label_list]
    if in_message_list is not None:
        body["messageListVisibility"] = "show" if in_message_list else "hide"
    return body


@tool
def list_labels() -> list[Label]:
    """List every label with its id, name, type and colour.

    Label ids are what modify_thread_labels takes.
    """
    labels = auth.call(auth.client().users().labels().list(userId="me")).get(
        "labels", []
    )
    return sorted((_label(x) for x in labels), key=lambda x: x.name)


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
def create_label(
    name: str,
    color: Color | None = None,
    in_label_list: Listed = "show",
    in_message_list: bool = True,
    create_parents: bool = True,
) -> Label:
    """Create a label.

    Use a slash for a nested label, such as Bills/2026/Q1. The levels above
    it that do not exist yet are created first, unless create_parents is
    false. in_label_list controls whether the label shows in Gmail's sidebar,
    in_message_list whether it shows on messages.
    """
    labels = auth.client().users().labels()
    settings = _settings(color, in_label_list, in_message_list)
    parts = name.split("/")
    if create_parents and len(parts) > 1:
        listing = auth.call(labels.list(userId="me")).get("labels", [])
        existing = {x["name"].lower() for x in listing}
        for depth in range(1, len(parts)):
            parent = "/".join(parts[:depth])
            if parent.lower() not in existing:
                auth.call(
                    labels.create(
                        userId="me",
                        body={
                            "name": parent,
                            "labelListVisibility": "labelShow",
                            "messageListVisibility": "show",
                        },
                    )
                )
    made = auth.call(
        labels.create(userId="me", body={"name": name, **settings})
    )
    return _label(made)


@tool
def update_label(
    label_id: str,
    name: str = "",
    color: Color | None = None,
    in_label_list: Listed | None = None,
    in_message_list: bool | None = None,
) -> Label:
    """Rename a label or change its colour and visibility.

    Anything left out stays as it is. Messages that carry the label keep it.
    """
    body = _settings(color, in_label_list, in_message_list)
    if name:
        body["name"] = name
    if not body:
        raise ToolError("Give a name, color or visibility to change.")
    changed = auth.call(
        auth.client()
        .users()
        .labels()
        .patch(userId="me", id=label_id, body=body)
    )
    return _label(changed)


@tool
def delete_label(label_id: str) -> Deleted:
    """Delete a label for good.

    The label comes off every message that carried it. The messages stay.
    """
    auth.call(auth.client().users().labels().delete(userId="me", id=label_id))
    return Deleted(id=label_id)
