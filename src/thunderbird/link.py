"""The link to a Thunderbird add-on that reads the mailbox for this server.

Thunderbird holds the sign-in. Its add-on asks this server for work over
HTTP on 127.0.0.1, runs it with Thunderbird's add-on API and posts the answer
back. Every request must carry the secret kept in the account's link file,
so nothing else on the machine can pose as the add-on.

Each Claude Code session starts its own copy of this server, and only one
can hold the port. The others pass their commands to the one that does. When
that one closes, a copy waiting on it takes the port over and runs a read
again. It does not repeat a change, because the add-on may still finish it.
"""

import hmac
import http.client
import io
import json
import os
import queue
import secrets
import select
import socket
import stat
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from socketserver import TCPServer

from mcp.server.mcpserver.exceptions import ToolError

from multi_email_mcp.shared import config

PICKUP = 10
ANSWER = 120
LONG = 1800
REFUSED = "Thunderbird could not do this:"
MARGIN = 15
UNFINISHED = (
    "Thunderbird has not answered yet. If this was a change it "
    "may still be running: search again before repeating it."
)
CLOSED = (
    "Another session was passing this on to Thunderbird and closed before "
    "the answer came. A read is safe to repeat. A change may be done or "
    "still running: check the mailbox before repeating it."
)
UNKNOWN = "That was not a command this server knows."
READS = {"profile", "folders", "search", "message", "attachment"}
POLL = 25
STEP = 1
LOOKS = 3
LIMIT = 64 * 1024 * 1024

_lock = threading.Lock()
_binding = threading.Lock()
_todo = queue.Queue()
_taken = threading.Event()
_answers = queue.Queue()
_server = None
_token = b""
_leftover_ends = 0.0


def path():
    """Where the account's link file is kept."""
    return os.path.join(config.HOME, "thunderbird", f"{config.ACCOUNT}.json")


def settings():
    """Read the account's link file, refusing one that others can read."""
    try:
        mode = os.stat(path()).st_mode
    except OSError as e:
        raise ToolError(config.REAUTH) from e
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise ToolError(f"{path()} must be readable only by you.")
    with open(path()) as f:
        return json.load(f)


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = self.headers.get("Content-Length", "")
        if not length.isdigit() or int(length) > LIMIT:
            return self._reply(400)
        try:
            data = json.loads(self.rfile.read(int(length)))
            given = str(data.get("token", "")).encode()
        except (ValueError, AttributeError, OSError):
            return self._reply(400)
        if not hmac.compare_digest(given, _token):
            return self._reply(403)
        if self.path == "/done":
            _answers.put(data)
            return self._reply(200)
        if self.path == "/call":
            return self._reply(200, self._call(data))
        if self.path != "/next":
            return self._reply(404)
        job = self._job()
        if job is not None:
            self._reply(200, job)
        elif not self._gone():
            self._reply(204)

    def _call(self, data):
        """Run a command another copy of this server passed on."""
        try:
            wait = min(float(data.get("wait") or ANSWER), LONG)
            return {"result": _run(data.get("command"), data["args"], wait)}
        except ToolError as e:
            return {"error": str(e)}
        except (KeyError, TypeError, ValueError):
            return {"error": UNKNOWN}

    def _gone(self):
        """True once the add-on has hung up, as when Thunderbird closes."""
        return bool(select.select([self.connection], [], [], 0)[0])

    def _job(self):
        """Wait for a job, but never hand one to an add-on that has left."""
        waited = 0
        while waited < POLL and not self._gone():
            try:
                job = _todo.get(timeout=STEP)
            except queue.Empty:
                waited += STEP
                continue
            if self._gone():
                _todo.put(job)
                return None
            _taken.set()
            return job
        return None

    def _reply(self, status, body=None):
        raw = b"" if body is None else json.dumps(body).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except OSError:
            self.close_connection = True

    def log_message(self, format, *args):
        pass


class _Server(ThreadingHTTPServer):
    # HTTPServer's own looks up a host name, over 30 s on some Macs.
    server_bind = TCPServer.server_bind


def listen():
    """Start answering the add-on, and say whether this copy holds the port.

    False means another program has it, most likely another copy of this
    server. It is tried again on every call, so a copy takes over when the
    one before it exits.
    """
    global _server, _token
    with _binding:
        if _server is not None:
            return True
        found = settings()
        _token = found["token"].encode()
        try:
            server = _Server(("127.0.0.1", found["port"]), _Handler)
        except OSError:
            return False
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        _server = server
        return True


def _run(command, args, wait):
    """Hand one command to the add-on and wait for its answer.

    One command runs at a time. A command the add-on never picks up is
    withdrawn, so it cannot run later on its own. The add-on is told how
    long its answer is waited for, and gives the command up after that, so
    one that Thunderbird never finishes cannot hold up the next. When this
    copy took over from one that closed, the add-on may still be busy with a
    read for that one, so the pick-up gets as long as a read can take.
    """
    with _lock:
        job = {
            "id": secrets.token_hex(8),
            "command": command,
            "args": args,
            "wait": wait,
        }
        _taken.clear()
        _todo.put(job)
        if not _taken.wait(max(PICKUP, _leftover_ends - time.monotonic())):
            try:
                _todo.get_nowait()
            except queue.Empty:
                pass
            else:
                raise ToolError(
                    "Thunderbird is not answering. Open Thunderbird and "
                    "check that the multi-email-mcp add-on is enabled. If "
                    "an earlier change is still running, wait for it."
                )
        while True:
            try:
                answer = _answers.get(timeout=wait)
            except queue.Empty:
                raise ToolError(UNFINISHED) from None
            if answer.get("id") == job["id"]:
                break
        if "error" in answer:
            raise ToolError(f"{REFUSED} {answer['error']}")
        return answer.get("result")


def _post(patience, **body):
    """Ask the copy of this server that holds the port, and read its answer."""
    found = settings()
    request = urllib.request.Request(
        f"http://127.0.0.1:{found['port']}/call",
        data=json.dumps({"token": found["token"], **body}).encode(),
    )
    with urllib.request.urlopen(request, timeout=patience) as reply:
        return json.loads(reply.read())


def _copy_closed():
    """Whether a lost answer means that a copy of this server closed.

    Then the port is free, or another copy has it by now and answers a
    request without a command at once. A closing copy can drop its calls just
    before its port, so another program is only blamed after a few looks.
    """
    global _leftover_ends
    for _ in range(LOOKS):
        if listen():
            _leftover_ends = time.monotonic() + ANSWER
            return True
        try:
            return _post(MARGIN) == {"error": UNKNOWN}
        except (OSError, ValueError, http.client.HTTPException):
            time.sleep(STEP)
    return False


def _forward(command, args, wait):
    """Pass one command to the copy of this server that holds the port.

    It waits a little longer than that copy does, so that copy's own
    account of a slow answer is the one reported.
    """
    try:
        answer = _post(
            PICKUP + wait + MARGIN, command=command, args=args, wait=wait
        )
    except TimeoutError:
        raise ToolError(UNFINISHED) from None
    except (OSError, ValueError, http.client.HTTPException) as e:
        if isinstance(getattr(e, "reason", None), TimeoutError):
            raise ToolError(UNFINISHED) from None
        if _copy_closed():
            raise ToolError(CLOSED) from None
        raise ToolError(
            f"Port {settings()['port']} is held by something that is not "
            f"this server: {e}"
        ) from e
    if "error" in answer:
        raise ToolError(answer["error"])
    return answer.get("result")


def _send(command, args, wait):
    if listen():
        return _run(command, args, wait)
    return _forward(command, args, wait)


def call(command, wait=None, **args):
    """Have the add-on run one command and return its result.

    wait is how long to give the add-on, for a change to many messages. A
    read whose answer was lost because another copy closed runs once more.
    """
    wait = ANSWER if wait is None else wait
    try:
        return _send(command, args, wait)
    except ToolError as e:
        if command not in READS or str(e) != CLOSED:
            raise
    return _send(command, args, wait)


def _write(path, raw):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(raw)
    os.chmod(path, 0o600)


def addon(found):
    """The add-on as the bytes of an .xpi file, with this link built in.

    The files come from the addon folder. Each account gets its own name
    and id, so Thunderbird can hold one add-on per mailbox.
    """
    source = resources.files("multi_email_mcp.thunderbird") / "addon"
    manifest = json.loads((source / "manifest.json").read_text())
    manifest["name"] += f" ({config.ACCOUNT})"
    gecko = manifest["browser_specific_settings"]["gecko"]
    gecko["id"] = f"{config.ACCOUNT}@multi-email-mcp"
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
        z.writestr("background.js", (source / "background.js").read_text())
        z.writestr("config.json", json.dumps(found))
    return packed.getvalue()


def busy():
    """True while the add-on and other copies rely on this one's port."""
    return _server is not None


def start():
    """Begin listening when the server starts, if the link is set up."""
    try:
        listen()
    except ToolError:
        pass


def sign_in():
    """Write the link file and the add-on to install in Thunderbird."""
    address = input("Address of the mailbox in Thunderbird: ").strip()
    if not address:
        sys.exit("No address given, so nothing was written.")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    found = {
        "address": address,
        "port": port,
        "token": secrets.token_urlsafe(32),
    }
    os.makedirs(os.path.dirname(path()), mode=0o700, exist_ok=True)
    _write(path(), json.dumps(found).encode())
    packed = path().removesuffix(".json") + ".xpi"
    _write(packed, addon(found))
    print(
        f"Wrote {packed}\n"
        "Install it in Thunderbird: Add-ons and Themes, the gear icon, "
        "Install Add-on From File. Keep the file private: it holds the "
        "secret this server expects."
    )
