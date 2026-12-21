"""The link to a Thunderbird add-on that reads the mailbox for this server.

Thunderbird holds the sign-in. Its add-on asks this server for work over
HTTP on 127.0.0.1, runs it with Thunderbird's add-on API and posts the answer
back. Every request must carry the secret kept in config.BRIDGE, so nothing
else on the machine can pose as the add-on.
"""

import hmac
import io
import json
import os
import queue
import secrets
import socket
import stat
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources

from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp.shared import config

PICKUP = 10
ANSWER = 120
POLL = 25
LIMIT = 64 * 1024 * 1024

_lock = threading.Lock()
_todo = queue.Queue()
_taken = threading.Event()
_answers = queue.Queue()
_server = None
_token = b""


def settings():
    """Read the account's link file, refusing one that others can read."""
    try:
        mode = os.stat(config.BRIDGE).st_mode
    except OSError as e:
        raise ToolError(config.REAUTH) from e
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise ToolError(f"{config.BRIDGE} must be readable only by you.")
    with open(config.BRIDGE) as f:
        return json.load(f)


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > LIMIT:
            return self._reply(413)
        try:
            data = json.loads(self.rfile.read(length))
            given = str(data.get("token", "")).encode()
        except (ValueError, AttributeError):
            return self._reply(400)
        if not hmac.compare_digest(given, _token):
            return self._reply(403)
        if self.path == "/done":
            _answers.put(data)
            return self._reply(200)
        if self.path != "/next":
            return self._reply(404)
        try:
            job = _todo.get(timeout=POLL)
        except queue.Empty:
            return self._reply(204)
        _taken.set()
        self._reply(200, job)

    def _reply(self, status, body=None):
        raw = b"" if body is None else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, format, *args):
        pass


def listen():
    """Start answering the add-on, once. The caller need not hold _lock."""
    global _server, _token
    if _server is not None:
        return
    found = settings()
    _token = found["token"].encode()
    try:
        _server = ThreadingHTTPServer(("127.0.0.1", found["port"]), _Handler)
    except OSError as e:
        raise ToolError(
            f"Port {found['port']} is taken, perhaps by another copy of "
            f"this server: {e}"
        ) from e
    _server.daemon_threads = True
    threading.Thread(target=_server.serve_forever, daemon=True).start()


def call(command, **args):
    """Have the add-on run one command and return its result.

    One command runs at a time. A command the add-on never picks up is
    withdrawn, so it cannot run later on its own.
    """
    with _lock:
        listen()
        job = {"id": secrets.token_hex(8), "command": command, "args": args}
        _taken.clear()
        _todo.put(job)
        if not _taken.wait(PICKUP):
            try:
                _todo.get_nowait()
            except queue.Empty:
                pass
            else:
                raise ToolError(
                    "Thunderbird is not answering. Open Thunderbird and "
                    "check that the multi-email-mcp add-on is enabled."
                )
        while True:
            try:
                answer = _answers.get(timeout=ANSWER)
            except queue.Empty:
                raise ToolError(
                    "Thunderbird took the request but sent no answer."
                ) from None
            if answer.get("id") == job["id"]:
                break
        if "error" in answer:
            raise ToolError(f"Thunderbird could not do this: {answer['error']}")
        return answer.get("result")


def _write(path, raw):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(raw)
    os.chmod(path, 0o600)


def addon(found):
    """The add-on as the bytes of an .xpi file, with this link built in."""
    manifest = {
        "manifest_version": 2,
        "name": f"multi-email-mcp ({config.ACCOUNT})",
        "version": "0.1.0",
        "description": "Lets the local multi-email-mcp server read mail.",
        "browser_specific_settings": {
            "gecko": {
                "id": f"{config.ACCOUNT}@multi-email-mcp",
                "strict_min_version": "128.0",
            }
        },
        "permissions": ["accountsRead", "messagesRead", "http://127.0.0.1/*"],
        "background": {"scripts": ["background.js"], "persistent": True},
    }
    script = resources.files("multi_email_mcp.thunderbird") / "addon.js"
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
        z.writestr("background.js", script.read_text())
        z.writestr("config.json", json.dumps(found))
    return packed.getvalue()


def start():
    """Begin listening when the server starts, if the link is set up."""
    try:
        listen()
    except ToolError:
        pass


def sign_in():
    """Write the link file and the add-on to install in Thunderbird."""
    address = input("Address of the mailbox in Thunderbird: ").strip()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    found = {
        "address": address,
        "port": port,
        "token": secrets.token_urlsafe(32),
    }
    os.makedirs(os.path.dirname(config.BRIDGE), mode=0o700, exist_ok=True)
    _write(config.BRIDGE, json.dumps(found).encode())
    packed = config.BRIDGE.removesuffix(".json") + ".xpi"
    _write(packed, addon(found))
    print(
        f"Wrote {packed}\n"
        "Install it in Thunderbird: Add-ons and Themes, the gear icon, "
        "Install Add-on From File. Keep the file private: it holds the "
        "secret this server expects."
    )
