"""The installed command, started as a real process and spoken to over MCP.

No sign-in is needed: the handshake and the tool list never touch Gmail.
"""

import json
import subprocess
import sys
import threading
from pathlib import Path

from multi_email_mcp import config, registry, server  # noqa: F401

COMMAND = str(Path(sys.executable).parent / "multi-email-mcp")


def rpc(id, method, params=None):
    message = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if id is not None:
        message["id"] = id
    return json.dumps(message) + "\n"


def test_server_starts_and_lists_its_tools():
    proc = subprocess.Popen(
        [COMMAND, "smoke"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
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

    assert replies[1]["result"]["serverInfo"]["name"] == "gmail-smoke"
    tools = replies[2]["result"]["tools"]
    assert {t["name"] for t in tools} == {fn.__name__ for fn in registry.TOOLS}
    assert all("outputSchema" in t for t in tools)


def test_command_without_an_account_prints_usage():
    done = subprocess.run(
        [COMMAND], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 1
    assert config.USAGE in done.stderr
