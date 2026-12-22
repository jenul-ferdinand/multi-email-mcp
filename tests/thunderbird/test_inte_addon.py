"""The add-on's own script, run by Node against a stand-in for Thunderbird.

The stand-in is addon_stub.js. Its search by attachment never returns a
page, as Thunderbird's does when it cannot read one of the messages.
"""

import json
import shutil
import subprocess
from importlib import resources
from pathlib import Path

import pytest

ADDON = resources.files("multi_email_mcp.thunderbird") / "addon"
STUB = Path(__file__).with_name("addon_stub.js")


def run(jobs):
    """Feed the add-on these jobs and return what the stand-in saw."""
    done = subprocess.run(
        ["node", str(STUB), str(ADDON / "background.js"), json.dumps(jobs)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.skipif(not shutil.which("node"), reason="Node is not installed")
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
