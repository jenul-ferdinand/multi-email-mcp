"""The link to the add-on, with a thread standing in for Thunderbird."""

import json
import os
import threading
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
    monkeypatch.setattr(config, "BRIDGE", str(tmp_path / "test.json"))
    monkeypatch.setattr("builtins.input", lambda prompt: "me@x.test")
    monkeypatch.setattr(link, "_server", None)
    link.sign_in()
    yield json.loads((tmp_path / "test.json").read_text())
    if link._server is not None:
        link._server.shutdown()
        link._server.server_close()


def addon(found, answer):
    """Take one job as the add-on would and answer it."""

    def run():
        _, job = post(found["port"], "/next", {"token": found["token"]})
        reply = {"token": found["token"], "id": job["id"], **answer(job)}
        post(found["port"], "/done", reply)

    threading.Thread(target=run, daemon=True).start()


def test_sign_in_writes_private_files_and_a_complete_addon(found, tmp_path):
    for name in ("test.json", "test.xpi"):
        assert os.stat(tmp_path / name).st_mode & 0o777 == 0o600
    with zipfile.ZipFile(tmp_path / "test.xpi") as packed:
        assert set(packed.namelist()) == {
            "manifest.json",
            "background.js",
            "config.json",
        }
        manifest = json.loads(packed.read("manifest.json"))
        assert json.loads(packed.read("config.json")) == found
    gecko = manifest["browser_specific_settings"]["gecko"]
    assert gecko["id"] == "test@multi-email-mcp"
    assert "messagesMove" not in manifest["permissions"]
    assert "compose" not in manifest["permissions"]


def test_call_hands_the_job_over_and_returns_the_result(found):
    link.listen()
    addon(found, lambda job: {"result": [job["command"], job["args"]]})
    assert link.call("search", folder="/INBOX") == [
        "search",
        {"folder": "/INBOX"},
    ]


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
    os.chmod(config.BRIDGE, 0o644)
    with pytest.raises(ToolError, match="only by you"):
        link.settings()


def test_a_missing_link_file_says_what_to_run(found):
    os.remove(config.BRIDGE)
    with pytest.raises(ToolError, match="thunderbird:test auth"):
        link.settings()
