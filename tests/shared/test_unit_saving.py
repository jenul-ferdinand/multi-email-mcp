"""What a saved file is called, and what happens when it is there already."""

import os

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp.shared import saving


@pytest.mark.parametrize(
    ("given", "saved"),
    [
        ("../../rates.pdf", "rates.pdf"),
        ("C:\\mail\\rates.pdf", "rates.pdf"),
        ("a\x00b\nc.pdf", "a_b_c.pdf"),
        ("bill\ud800.pdf", "bill?.pdf"),
        ("", "attachment"),
    ],
)
def test_a_name_from_mail_becomes_a_plain_file_name(outbox, given, saved):
    folder = outbox / "saved"
    path = saving.save(given, b"x", str(folder))
    assert path == str(folder / saved) and os.listdir(folder) == [saved]


def test_a_name_too_long_for_the_disk_keeps_its_end(outbox):
    path = saving.save("\u0db4" * 200 + " 2026.pdf", b"x", str(outbox))
    name = os.path.basename(path)
    assert name.endswith("\u0db4 2026.pdf") and len(name.encode()) <= 255


def test_a_file_can_be_saved_again_but_not_over_a_different_one(outbox):
    path = saving.save("bill.pdf", b"one", str(outbox))
    assert saving.save("bill.pdf", b"one", str(outbox)) == path
    for other in (b"two", b"longer"):
        with pytest.raises(ToolError, match="already exists with other"):
            saving.save("bill.pdf", other, str(outbox))
    assert (outbox / "bill.pdf").read_bytes() == b"one"
    saving.save("bill.pdf", b"two", str(outbox), overwrite=True)
    assert (outbox / "bill.pdf").read_bytes() == b"two"


def test_a_file_the_disk_refuses_is_explained(outbox):
    with pytest.raises(ToolError, match="Could not save .*bill.pdf: "):
        saving.save("bill.pdf", b"x", str(outbox / "rates.pdf"))
