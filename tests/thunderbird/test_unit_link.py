"""The link to the add-on, with a thread standing in for Thunderbird."""

import json
import os
import socket
import threading
import time
import urllib.error
import urllib.request
import zipfile

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp.shared import config
from multi_email_mcp.thunderbird import link


def post(port, path, body):
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode()
    )
    with urllib.request.urlopen(request, timeout=10) as reply:
        return reply.status, json.loads(reply.read() or b"null")


@pytest.fixture
def found(tmp_path, monkeypatch):
    """A link file on a free port, and the listener stopped afterwards."""
    config.use("thunderbird:test")
    monkeypatch.setattr(config, "HOME", str(tmp_path))
    monkeypatch.setattr("builtins.input", lambda prompt: "me@x.test")
    monkeypatch.setattr(link, "_server", None)
    monkeypatch.setattr(link, "_leftover_ends", 0.0)
    monkeypatch.setattr(link, "STEP", 0.05)
    link.sign_in()
    yield json.loads((tmp_path / "thunderbird" / "test.json").read_text())
    if link._server is not None:
        link._server.shutdown()
        link._server.server_close()


def addon(found, answer, after=0.0):
    """Take one job as the add-on would, trying until it can, and answer it."""

    def run():
        time.sleep(after)
        job = None
        while not job:
            try:
                _, job = post(found["port"], "/next", {"token": found["token"]})
            except OSError:
                time.sleep(link.STEP)
        reply = {"token": found["token"], "id": job["id"], **answer(job)}
        try:
            post(found["port"], "/done", reply)
        except OSError:
            pass

    threading.Thread(target=run, daemon=True).start()


def closing_copy(found, then=lambda: None, said=b"", late=False):
    """Hold the port as another copy would, and close while a call waits.

    said is how much of an answer it gets out. A late one hangs up on the
    call first and gives up the port only when it is asked again.
    """
    holder = socket.create_server(("127.0.0.1", found["port"]))

    def run():
        if late:
            holder.accept()[0].close()
        peer, _ = holder.accept()
        peer.recv(65536)
        holder.close()
        then()
        peer.sendall(said)
        peer.close()

    threading.Thread(target=run, daemon=True).start()


def test_sign_in_writes_private_files_and_a_complete_addon(found, tmp_path):
    folder = tmp_path / "thunderbird"
    for name in ("test.json", "test.xpi"):
        assert os.stat(folder / name).st_mode & 0o777 == 0o600
    with zipfile.ZipFile(folder / "test.xpi") as packed:
        assert set(packed.namelist()) == {
            "manifest.json",
            "background.js",
            "config.json",
        }
        manifest = json.loads(packed.read("manifest.json"))
        assert json.loads(packed.read("config.json")) == found
    gecko = manifest["browser_specific_settings"]["gecko"]
    assert gecko["id"] == "test@multi-email-mcp"
    for dangerous in ("messagesDelete", "compose", "compose.send"):
        assert dangerous not in manifest["permissions"]


def test_call_hands_the_job_over_and_returns_the_result(found):
    link.listen()
    addon(found, lambda job: {"result": [job["command"], job["args"]]})
    assert link.call("search", folder="/INBOX") == [
        "search",
        {"folder": "/INBOX"},
    ]


def test_the_addon_is_told_how_long_its_answer_is_waited_for(found):
    link.listen()
    addon(found, lambda job: {"result": job["wait"]})
    assert link.call("move", wait=7) == 7
    addon(found, lambda job: {"result": job["wait"]})
    assert link.call("search") == link.ANSWER


def test_an_error_from_the_addon_reaches_the_agent(found):
    link.listen()
    addon(found, lambda job: {"error": "No such message"})
    with pytest.raises(ToolError, match="No such message"):
        link.call("message", id="x")


def test_a_wrong_secret_is_refused(found):
    link.listen()
    with pytest.raises(urllib.error.HTTPError) as refused:
        post(found["port"], "/next", {"token": "guess"})
    assert refused.value.code == 403


def test_a_job_nobody_takes_is_withdrawn(found, monkeypatch):
    monkeypatch.setattr(link, "PICKUP", 0.05)
    with pytest.raises(ToolError, match="Open Thunderbird"):
        link.call("profile")
    assert link._todo.empty()


def test_a_link_file_others_can_read_is_refused(found):
    os.chmod(link.path(), 0o644)
    with pytest.raises(ToolError, match="only by you"):
        link.settings()


def test_a_missing_link_file_says_what_to_run(found):
    os.remove(link.path())
    with pytest.raises(ToolError, match="thunderbird:test auth"):
        link.settings()


def test_a_job_is_not_given_to_an_addon_that_hung_up(found):
    link.listen()
    left = socket.create_connection(("127.0.0.1", found["port"]))
    body = json.dumps({"token": found["token"]}).encode()
    head = f"POST /next HTTP/1.1\r\nContent-Length: {len(body)}\r\n\r\n"
    left.sendall(head.encode() + body)
    left.close()
    addon(found, lambda job: {"result": "answered"})
    assert link.call("profile") == "answered"


def test_a_second_copy_passes_its_commands_to_the_first(found, monkeypatch):
    link.listen()
    owner = link._server
    monkeypatch.setattr(link, "_server", None)
    addon(found, lambda job: {"error": "No such message"})
    with pytest.raises(ToolError, match="could not do this: No such message"):
        link.call("message", id="x")
    addon(found, lambda job: {"result": job["command"]})
    assert link.call("profile") == "profile"
    assert link._server is None
    monkeypatch.setattr(link, "_server", owner)


@pytest.mark.parametrize("late", [False, True])
def test_a_change_is_not_repeated_when_the_copy_passing_it_on_closes(
    found, monkeypatch, late
):
    monkeypatch.setattr(link, "_run", lambda *job: pytest.fail("ran again"))
    closing_copy(found, late=late)
    with pytest.raises(ToolError, match="closed before .* check the mailbox"):
        link.call("move", ids=["x"], folder="/Bills")


@pytest.mark.parametrize(
    "said", [b"", b"HTTP/1.0 200 OK\r\nContent-Length: 99\r\n\r\n{"]
)
def test_a_read_carries_on_when_the_copy_passing_it_on_closes(found, said):
    def back():
        addon(found, lambda job: {"result": [job["command"], job["args"]]})

    closing_copy(found, back, said)
    assert link.call("attachment", id="x") == ["attachment", {"id": "x"}]


def test_a_read_that_carries_on_lets_the_addon_finish_first(found, monkeypatch):
    monkeypatch.setattr(link, "PICKUP", 0.05)
    closing_copy(
        found, lambda: addon(found, lambda job: {"result": "found"}, after=0.5)
    )
    assert link.call("search") == "found"


def test_a_copy_that_took_the_port_over_is_not_blamed(found):
    heirs = []

    def take_over():
        link.listen()
        heirs.append(link._server)
        link._server = None

    closing_copy(found, take_over)
    with pytest.raises(ToolError, match="closed before the answer came"):
        link.call("move", ids=["x"], folder="/Bills")
    assert not link.busy()
    link._server = heirs[0]


@pytest.mark.parametrize("said", [b"not http\r\n\r\n", b""])
def test_a_port_held_by_another_program_is_reported(found, said):
    def babble(listener):
        while True:
            peer, _ = listener.accept()
            peer.sendall(said)
            peer.close()

    with socket.socket() as other:
        other.bind(("127.0.0.1", found["port"]))
        other.listen()
        threading.Thread(target=babble, args=(other,), daemon=True).start()
        with pytest.raises(ToolError, match="not this server"):
            link.call("profile")


def test_a_slow_answer_says_the_change_may_still_be_running(found, monkeypatch):
    link.listen()
    monkeypatch.setattr(link, "MARGIN", 1)
    addon(found, lambda job: time.sleep(0.5) or {"result": "late"})
    with pytest.raises(ToolError, match="may still be running"):
        link.call("move_matching", wait=0.1)

    owner = link._server
    monkeypatch.setattr(link, "_server", None)
    addon(found, lambda job: time.sleep(0.5) or {"result": "late"})
    with pytest.raises(ToolError, match="may still be running"):
        link.call("move_matching", wait=0.1)
    monkeypatch.setattr(link, "_server", owner)


def test_sign_in_without_an_address_writes_nothing(tmp_path, monkeypatch):
    config.use("thunderbird:test")
    monkeypatch.setattr(config, "HOME", str(tmp_path))
    monkeypatch.setattr("builtins.input", lambda prompt: "  ")
    with pytest.raises(SystemExit):
        link.sign_in()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("length", ["-1", "abc", str(link.LIMIT + 1)])
def test_a_bad_length_is_refused(found, length):
    link.listen()
    with socket.create_connection(("127.0.0.1", found["port"])) as raw:
        head = f"POST /next HTTP/1.1\r\nContent-Length: {length}\r\n\r\n"
        raw.sendall(head.encode())
        assert raw.recv(64).startswith(b"HTTP/1.0 400")
