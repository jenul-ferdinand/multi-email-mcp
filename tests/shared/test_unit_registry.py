"""Which tools read, which change the mailbox, and which cannot be undone."""

from multi_email_mcp import gmail, thunderbird  # noqa: F401
from multi_email_mcp.shared import registry

READ = {
    "get_profile",
    "search_threads",
    "get_thread",
    "get_threads",
    "get_message",
    "download_attachment",
    "download_attachments",
    "list_labels",
    "list_filters",
    "get_draft",
    "list_drafts",
    "count_matching",
    "count_senders",
    "list_bulk_senders",
}
PERMANENT = {
    "send_message",
    "reply",
    "forward",
    "delete_draft",
    "delete_label",
    "unsubscribe",
    "create_filter",
    "delete_filter",
}


THUNDERBIRD = {
    "get_profile",
    "list_folders",
    "search_messages",
    "get_message",
    "get_messages",
    "download_attachment",
    "download_attachments",
}


def names(kind, provider="gmail"):
    return {
        fn.__name__
        for fn in registry.tools(provider)
        if registry.KINDS[fn] == kind
    }


def test_every_tool_carries_exactly_one_mark():
    assert set(registry.KINDS) == set(registry.TOOLS)
    assert len(registry.TOOLS) == len(set(registry.TOOLS))


def test_only_these_tools_count_as_read_only():
    assert names("read") == READ


def test_thunderbird_tools_read_or_change_and_none_is_permanent():
    assert names("read", "thunderbird") == THUNDERBIRD
    assert names("change", "thunderbird") == {
        "move_messages",
        "trash_messages",
        "mark_messages",
        "create_folder",
        "rename_folder",
        "move_matching",
        "mark_matching",
    }
    assert names("permanent", "thunderbird") == set()


def test_what_cannot_be_undone_is_marked_permanent():
    assert names("permanent") == PERMANENT


def test_hints_match_the_marks():
    read, change, permanent = (
        registry.ANNOTATIONS[kind] for kind in ("read", "change", "permanent")
    )
    assert read.read_only_hint is True
    assert (change.read_only_hint, change.destructive_hint) == (False, False)
    assert (permanent.read_only_hint, permanent.destructive_hint) == (
        False,
        True,
    )
