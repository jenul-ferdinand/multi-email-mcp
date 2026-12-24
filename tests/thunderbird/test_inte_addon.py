"""The add-on's own script, run by Node against a stand-in for Thunderbird.

The stand-in is addon_stub.js. Its search by attachment never returns a
page, as Thunderbird's does when it cannot read one of the messages. Like
Thunderbird 162, it compares a subject by case and wants a whole address.
After a rename its provider refuses the folder for a minute, and the folder
looks empty until it is shown. Showing a folder leaves it loud: a later
connection error there is put on screen, until a message in it is updated.
A folder change its provider refuses is never answered, and after a refused
rename of /Haunted the new name is listed all the same. Its clock runs ahead,
so no test waits.
"""

import json
import shutil
import subprocess
from importlib import resources
from pathlib import Path

import pytest

ADDON = resources.files("multi_email_mcp.thunderbird") / "addon"
STUB = Path(__file__).with_name("addon_stub.js")
pytestmark = pytest.mark.skipif(
    not shutil.which("node"), reason="Node is not installed"
)


MAILBOX = [
    {
        "id": 1,
        "headerMessageId": "notice",
        "subject": "Rates Notice",
        "author": "Council <rates@council.test>",
        "recipients": ["Me <me@x.test>"],
        "ccList": ["Ann <ann@shop.test>"],
        "attachments": ["rates.pdf"],
    },
    {
        "id": 2,
        "headerMessageId": "reminder",
        "subject": "Your rates are due",
        "author": "news@mail.council.test",
        "bccList": ["bob@shop.test"],
    },
    {
        "id": 3,
        "headerMessageId": "lunch",
        "subject": "Lunch",
        "author": "Bob <bob@x.test>",
        "recipients": ["me@x.test"],
        "attachments": ["menu.pdf"],
    },
]


def run(jobs, mailbox=({},)):
    """Feed the add-on these jobs and return what the stand-in saw."""
    script = str(ADDON / "background.js")
    done = subprocess.run(
        ["node", str(STUB), script, json.dumps(jobs), json.dumps(mailbox)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def search(mailbox, **where):
    """Search the stand-in's mailbox: the answer and what the add-on did."""
    args = {"offset": 0, "max_results": 50, **where}
    seen = run([{"id": "1", "command": "search", "args": args}], mailbox)
    return seen["answers"][0]["result"], seen


def rename(folder, *names):
    """Rename a stand-in folder to each name in turn, with no pause."""
    paths = [folder, *(f"/{name}" for name in names)]
    seen = run(
        [
            {
                "id": name,
                "command": "rename_folder",
                "args": {"folder": path, "name": name},
            }
            for path, name in zip(paths, names)
        ]
    )
    return seen["answers"][-1]["result"], seen


def test_a_search_that_never_returns_is_given_up_and_the_next_job_runs():
    where = {"folder": "/Sent", "offset": 0, "max_results": 20}
    marking = {"folder": "/Sent", "expected": 1, "set_read": True}
    seen = run(
        [
            {
                "id": "1",
                "command": "search",
                "args": {**where, "attachment": True},
                "wait": 0.2,
            },
            {"id": "2", "command": "mark_matching", "args": marking},
        ]
    )
    stuck, marked = seen["answers"]
    assert stuck["id"] == "1"
    assert "search did not finish in 0.2 seconds" in stuck["error"]
    assert seen["aborted"] == ["stuck"]
    assert marked == {"token": "t", "id": "2", "result": {"count": 1}}


@pytest.mark.parametrize(
    "where, expected",
    [
        ({"subject": "RATES"}, ["notice", "reminder"]),
        ({"author": "@Council.test"}, ["notice"]),
        ({"author": "council.test"}, ["notice", "reminder"]),
        ({"author": "Rates@council.test"}, ["notice"]),
        ({"author": "s@council.test"}, []),
        ({"recipients": "ME@x"}, ["notice", "lunch"]),
        ({"recipients": "@shop.test"}, ["notice", "reminder"]),
        ({"recipients": "bob@shop.test"}, ["reminder"]),
        ({"subject": "rates", "author": "bob"}, []),
    ],
)
def test_a_search_finds_text_in_any_case_and_part_of_an_address(
    where, expected
):
    found, _ = search(MAILBOX, **where)
    assert [m["id"].split()[0] for m in found["messages"]] == expected
    assert found["total"] == len(expected) and found["capped"] is False


def test_thunderbird_is_handed_only_what_it_matches_correctly():
    where = {"folder": "/Sent", "unread": True, "body": "Total"}
    where["author"] = "rates@council.test"
    _, seen = search(MAILBOX, **where, subject="rates", recipients="@x.test")
    handed = {**where, "folderId": "f", "accountId": "a"}
    del handed["folder"]
    assert seen["queries"] == [{**handed, "returnMessageListId": True}]


def test_attachments_are_only_looked_for_in_mail_whose_headers_match():
    found, seen = search(MAILBOX, subject="rates", attachment=True)
    assert [m["id"] for m in found["messages"]] == ["notice /Sent"]
    assert seen["opened"] == [1, 2]
    found, _ = search(MAILBOX, subject="rates", attachment=False)
    assert [m["id"] for m in found["messages"]] == ["reminder /Sent"]


def test_only_real_matches_count_towards_the_limit():
    others = {"subject": "Lunch", "copies": 20100}
    found, _ = search([others, *MAILBOX], subject="rates")
    assert found["total"] == 2 and found["capped"] is False
    found, _ = search([{**others, "copies": 20000}, *MAILBOX], subject="lunch")
    assert found["total"] == 20001 and found["capped"] is True


def test_a_renamed_folder_is_shown_once_the_provider_has_it():
    folder, seen = rename("/Full", "New")
    assert (folder["path"], folder["total"]) == ("/New", 3)
    assert len(seen["shown"]) == 1 and seen["refused"] == []


def test_no_folder_shown_for_a_rename_is_left_loud():
    _, seen = rename("/Full", "New")
    assert seen["shown"] and seen["loud"] == []


def test_a_renamed_empty_folder_is_not_shown_and_can_be_renamed_again():
    folder, seen = rename("/Empty", "New", "Newer")
    assert (folder["path"], folder["total"]) == ("/Newer", 0)
    assert seen["shown"] == [] and seen["refused"] == []


def test_a_rename_the_provider_never_finishes_still_answers_in_time():
    folder, seen = rename("/Stuck", "New")
    assert folder["path"] == "/New" and seen["clock"] < 300


@pytest.mark.parametrize(
    "command, where, listed",
    [
        ("rename_folder", {"folder": "/Locked"}, False),
        ("rename_folder", {"folder": "/Haunted"}, True),
        ("create_folder", {"parent": "/Locked"}, False),
    ],
)
def test_a_refused_folder_change_soon_fails_whatever_is_listed(
    command, where, listed
):
    change = {"id": "1", "command": command, "args": {**where, "name": "New"}}
    seen = run([change, {"id": "2", "command": "folders", "args": {}}])
    refused, after = seen["answers"]
    for part in ("did not go through", "probably refused", "list_folders"):
        assert part in refused["error"]
    assert seen["clock"] < 30
    assert ("/New" in [f["path"] for f in after["result"]]) is listed


def test_a_created_folder_is_returned():
    args = {"parent": "/Full", "name": "New"}
    seen = run([{"id": "1", "command": "create_folder", "args": args}])
    made = seen["answers"][0]["result"]
    assert (made["path"], made["total"]) == ("/Full/New", 0)
