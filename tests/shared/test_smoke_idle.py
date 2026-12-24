"""Servers that sleep while idle, as real processes with a short idle time.

A small stand-in keeps most of these fast. The ones that rest on how the MCP
library behaves use the library, or the real command.
"""

import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from multi_email_mcp.shared import idle

SHORT = """
import sys
from multi_email_mcp.shared import idle
idle.IDLE = 0.3
idle.NAP = "import sys; print('asleep', file=sys.stderr)" + idle.NAP
"""
MAIN = """
from multi_email_mcp import server
server.main()
"""
SLOW_TOOL = """
import time
from mcp.server.mcpserver import MCPServer
def slow() -> str:
    time.sleep(0.5)
    return "done"
server = MCPServer("slow")
server.add_tool(slow)
idle.run(server)
"""
# Keeps the pipes to itself and sends stray output to stderr, as MCP does.
STAND_IN = """
import json, os, time
born = time.time_ns()
class StandIn:
    def run(self):
        requests, answers = os.fdopen(os.dup(0)), os.fdopen(os.dup(1), "w")
        os.dup2(2, 1)
        for line in requests:
            print("stray output", flush=True)
            asked = json.loads(line)
            time.sleep(asked["params"].get("wait", 0))
            pad = "y" * asked["params"].get("back", 0)
            answer = {"id": asked["id"], "result": [born, len(line), pad]}
            print(json.dumps(answer), file=answers, flush=True)
idle.run(StandIn())
"""
WHO = {"name": "smoke-test", "version": "0"}
ENVELOPE = {
    "_meta": {
        "io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientInfo": WHO,
        "io.modelcontextprotocol/clientCapabilities": {},
    }
}


class Client:
    """Runs one server and talks to it over a socket, as Claude Code does."""

    def __init__(self, code, *args, **environment):
        ours, theirs = socket.socketpair()
        self.process = subprocess.Popen(
            [sys.executable, "-c", code, *args],
            stdin=theirs,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={**os.environ, **environment},
        )
        theirs.close()
        self.stdin = os.fdopen(ours.detach(), "wb")
        self.naps = threading.Semaphore(0)
        self.watchdog = threading.Timer(30, self.process.kill)
        self.watchdog.start()
        threading.Thread(target=self.count_naps, daemon=True).start()

    def count_naps(self):
        for line in self.process.stderr:
            if line == b"asleep\n":
                self.naps.release()

    def sleeps(self, within=20):
        """Whether the server goes to sleep in that many seconds."""
        return self.naps.acquire(timeout=within)

    def write(self, raw):
        self.stdin.write(raw)
        self.stdin.flush()

    def send(self, method, id=None, **params):
        self.write(message(method, id, **params))

    def read(self, id):
        line = self.process.stdout.readline()
        assert line, "the server exited or hung"
        answer = json.loads(line)
        assert answer.get("id") == id, answer
        return answer.get("result")

    def ask(self, id, method="x", **params):
        self.send(method, id, **params)
        return self.read(id)

    def greet(self):
        hello = {"capabilities": {}, "clientInfo": WHO}
        self.send("initialize", 0, protocolVersion="2025-06-18", **hello)
        self.send("notifications/initialized")

    def hang_up(self):
        """Close the connection and return the exit code."""
        self.stdin.close()
        return self.process.wait(20)


def message(method, id=None, **params):
    found = {"jsonrpc": "2.0", "method": method, "params": params}
    if id is not None:
        found["id"] = id
    return json.dumps(found).encode() + b"\n"


@pytest.fixture
def start():
    """Start servers that are gone when the test ends."""
    clients = []

    def start(*args, **environment):
        clients.append(Client(*args, **environment))
        return clients[-1]

    yield start
    for client in clients:
        client.watchdog.cancel()
        client.process.kill()
        client.process.wait()


@pytest.mark.parametrize("protocol", ["old", "new", "new, slow start"])
def test_the_real_command_sleeps_and_wakes_unnoticed(start, protocol):
    client = start(SHORT + MAIN, "smoke", MULTI_EMAIL_MCP_READ_ONLY="1")
    envelope = {}
    if protocol == "old":
        client.greet()
        client.read(0)
    else:
        envelope = ENVELOPE
        client.send("server/discover", "probe", **envelope)
        if protocol == "new, slow start":  # Claude Code then tries both.
            client.greet()
            client.process.stdout.readline()
        client.process.stdout.readline()
        wanted = {"notifications": {"toolsListChanged": True}}
        client.send("subscriptions/listen", "news", **envelope, **wanted)
        client.read(None)
    assert client.sleeps()
    tools = client.ask(1, "tools/list", **envelope)["tools"]
    names = {tool["name"] for tool in tools}
    assert "search_threads" in names and "send_message" not in names
    assert client.sleeps()
    assert client.ask(2, "tools/list", **envelope)["tools"] == tools
    assert client.sleeps()
    assert client.hang_up() == 0
    assert client.process.stdout.read() == b""


def test_an_awake_server_exits_soon_after_the_client_hangs_up(start):
    client = start(MAIN, "smoke")
    client.greet()
    client.read(0)
    hung_up = time.monotonic()
    assert client.hang_up() == 0
    assert time.monotonic() - hung_up < 1


def test_a_cancelled_call_keeps_the_server_awake(start):
    client = start(SHORT + SLOW_TOOL)
    client.greet()
    client.send("tools/call", 1, name="slow", arguments={})
    client.send("tools/list", 2)
    client.read(0)
    client.read(2)
    client.send("notifications/cancelled", requestId=1)
    assert not client.sleeps(within=1.5)
    assert client.ask(3, "tools/list")


def test_the_thunderbird_copy_with_the_port_stays_awake(start, tmp_path):
    folder = tmp_path / ".config" / "multi-email-mcp" / "thunderbird"
    folder.mkdir(parents=True)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    link = {"address": "me@x.test", "port": port, "token": "t"}
    (folder / "smoke.json").write_text(json.dumps(link))
    (folder / "smoke.json").chmod(0o600)

    def copy():
        client = start(SHORT + MAIN, "thunderbird:smoke", HOME=str(tmp_path))
        client.greet()
        client.read(0)
        return client

    first, second = copy(), copy()
    assert second.sleeps()
    assert not first.sleeps(within=0.6)


@pytest.mark.parametrize("kind", ["pipe", "socket"])
@pytest.mark.parametrize("sent, printed", [(b"x", b"awake"), (b"", b"")])
def test_a_sleeper_wakes_for_input_but_not_for_a_hang_up(kind, sent, printed):
    if kind == "pipe":
        theirs, ours = os.pipe()
    else:
        theirs, ours = (end.detach() for end in socket.socketpair())
    os.write(ours, sent)
    os.close(ours)
    server = [sys.executable, "-c", "print('awake', end='')"]
    nap = subprocess.run(
        [sys.executable, "-I", "-S", "-c", idle.NAP, *server],
        stdin=theirs,
        capture_output=True,
        timeout=20,
        check=True,
    )
    os.close(theirs)
    assert (nap.stdout, nap.stderr) == (printed, b"")


def test_sigterm_ends_a_sleeping_server(start):
    client = start(SHORT + STAND_IN)
    assert client.sleeps()
    client.process.terminate()
    assert client.process.wait(5) == -signal.SIGTERM


@pytest.mark.parametrize("program", ["/nowhere", ""])
def test_a_server_that_cannot_go_to_sleep_stays_up(start, program):
    client = start(SHORT + f"sys.executable = {program!r}\n" + STAND_IN)
    born, *_ = client.ask(1)
    time.sleep(1)
    assert client.ask(2)[0] == born
    assert client.hang_up() == 0


def test_big_messages_cross_a_sleep_whole(start):
    client = start(SHORT + STAND_IN)
    born, *_ = client.ask(1)
    assert client.sleeps()
    big = {"pad": "x" * 300_000, "back": 300_000}
    woken, size, pad = client.ask(2, **big)
    assert woken != born
    assert size == len(message("x", 2, **big)) and pad == "y" * 300_000


def test_half_a_message_keeps_the_server_awake_for_the_rest(start):
    client = start(SHORT + STAND_IN)
    assert client.sleeps()
    raw = message("x", 1)
    client.write(raw[:20])
    assert not client.sleeps(within=1)
    client.write(raw[20:])
    assert client.read(1)[1] == len(raw)


def test_a_message_that_is_waiting_comes_before_a_sleep(start):
    client = start(SHORT + "idle.IDLE = 0\n" + STAND_IN)
    assert client.ask(1) and client.ask(2)


def test_a_call_longer_than_the_idle_time_is_finished_first(start):
    client = start(SHORT + STAND_IN)
    assert client.sleeps()
    client.send("x", 1, wait=1)
    assert not client.sleeps(within=0.8)
    client.read(1)
    assert client.sleeps()


def test_the_quiet_time_starts_at_the_last_answer(start):
    client = start(SHORT + "idle.IDLE = 1.5\n" + STAND_IN)
    client.ask(1, wait=1.4)
    assert not client.sleeps(within=0.5)


def test_an_answer_still_arrives_after_the_client_hangs_up(start):
    client = start(SHORT + STAND_IN)
    client.send("x", 1, wait=0.1, back=300_000)
    client.stdin.close()
    assert len(client.read(1)[2]) == 300_000
    assert client.process.wait(5) == 0


@pytest.mark.parametrize(
    "line, found",
    [
        (b'{"id": 1, "method": "ping"}', ("1", "ping", False)),
        (b'{"id": "1", "result": {}}', ('"1"', None, False)),
        (b'{"id": 1, "error": {}}', ("1", None, True)),
        # Some clients give a notification an id of null.
        (b'{"id": null, "method": "x"}', (None, "x", False)),
        (b"[1]", (None, None, False)),
        (b"\xff", (None, None, False)),
        (b"[" * 100_000, (None, None, False)),
    ],
)
def test_any_line_can_be_read(line, found):
    assert idle._peek(line) == found


def test_windows_runs_the_server_as_it_is(monkeypatch):
    monkeypatch.setattr(idle, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(idle, "os", None)
    server = Mock()
    idle.run(server)
    server.run.assert_called_once_with()
