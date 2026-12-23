"""The installed command, started as a real process and spoken to over MCP.

No sign-in is needed: the handshake and the tool list never touch Gmail.
"""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

from multi_email_mcp import gmail, thunderbird  # noqa: F401
from multi_email_mcp.shared import config, registry

COMMAND = str(Path(sys.executable).parent / "multi-email-mcp")
WITHOUT_GOOGLE = """
import sys
for name in ("google", "googleapiclient", "google_auth_httplib2",
             "google_auth_oauthlib", "httplib2"):
    sys.modules[name] = None
from multi_email_mcp import server
server.main()
"""


def rpc(id, method, params=None):
    message = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if id is not None:
        message["id"] = id
    return json.dumps(message) + "\n"


def start_and_list_tools(account="smoke", **environment):
    """Start the server, do the handshake, and return its two replies."""
    proc = subprocess.Popen(
        [COMMAND, account],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        env={**os.environ, **environment},
    )
    watchdog = threading.Timer(30, proc.kill)
    watchdog.start()
    assert proc.stdin and proc.stdout
    try:
        client = {"name": "smoke-test", "version": "0"}
        proc.stdin.write(
            rpc(
                1,
                "initialize",
                {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": client,
                },
            )
            + rpc(None, "notifications/initialized")
            + rpc(2, "tools/list")
        )
        proc.stdin.flush()
        replies = {}
        while 2 not in replies:
            line = proc.stdout.readline()
            assert line, "server exited or hung before answering"
            reply = json.loads(line)
            replies[reply.get("id")] = reply
    finally:
        watchdog.cancel()
        proc.kill()
        proc.wait()
    return replies[1]["result"], replies[2]["result"]["tools"]


def test_server_starts_and_lists_its_tools():
    hello, tools = start_and_list_tools(MULTI_EMAIL_MCP_READ_ONLY="")
    assert hello["serverInfo"]["name"] == "gmail-smoke"
    expected = {fn.__name__ for fn in registry.tools("gmail")}
    assert {t["name"] for t in tools} == expected
    assert all("outputSchema" in t for t in tools)
    hints = {t["name"]: t["annotations"] for t in tools}
    assert hints["search_threads"]["readOnlyHint"] is True
    assert hints["send_message"]["destructiveHint"] is True


def test_read_only_server_offers_nothing_that_changes_the_mailbox():
    _, tools = start_and_list_tools(MULTI_EMAIL_MCP_READ_ONLY="1")
    names = {t["name"] for t in tools}
    assert "search_threads" in names and "get_threads" in names
    assert not names & {"send_message", "trash_thread", "create_draft"}
    assert all(t["annotations"]["readOnlyHint"] for t in tools)


def test_thunderbird_server_starts_without_a_link():
    hello, tools = start_and_list_tools(
        "thunderbird:smoke", MULTI_EMAIL_MCP_READ_ONLY=""
    )
    assert hello["serverInfo"]["name"] == "smoke"
    names = {fn.__name__ for fn in registry.tools("thunderbird")}
    assert {t["name"] for t in tools} == names


def test_read_only_thunderbird_server_cannot_file_mail():
    _, tools = start_and_list_tools(
        "thunderbird:smoke", MULTI_EMAIL_MCP_READ_ONLY="1"
    )
    names = {t["name"] for t in tools}
    assert "search_messages" in names and len(names) == 6
    assert all(t["annotations"]["readOnlyHint"] for t in tools)


def test_command_without_an_account_prints_usage():
    done = subprocess.run(
        [COMMAND], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 1
    assert config.USAGE in done.stderr


def start_without_google(account):
    """Start the server where none of Google's libraries can be imported."""
    return subprocess.run(
        [sys.executable, "-c", WITHOUT_GOOGLE, account],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_gmail_without_its_libraries_names_the_extra_to_install():
    done = start_without_google("smoke")
    assert done.returncode == 1
    assert "Install multi-email-mcp[gmail]" in done.stderr
    assert "Traceback" not in done.stderr


def test_thunderbird_starts_without_the_gmail_libraries():
    done = start_without_google("thunderbird:smoke")
    assert done.returncode == 0, done.stderr
