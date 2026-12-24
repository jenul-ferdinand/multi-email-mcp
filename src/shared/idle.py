"""Give the memory back while nobody uses the server.

A client starts one server per account in every session and keeps it until
the session ends. Most of them never get a call, and each holds about 70 MB,
nearly all of it loaded libraries. So after a quiet spell the process
replaces itself with a bare Python that waits for input, and that one starts
the server again when some arrives. The process id and the pipes stay the
same, so the client sees one server throughout.
"""

import json
import os
import select
import sys
import threading
import time

IDLE = 120
HELLO = b"MULTI_EMAIL_MCP_HELLO"
GREETING = ("initialize", "notifications/initialized")
LISTEN = "subscriptions/listen"  # Open all session, for news of new tools.
# Input that is ready but empty means the client hung up.
NAP = """
import fcntl, os, select, sys, termios
select.select([0], [], [])
if any(fcntl.ioctl(0, termios.FIONREAD, bytes(4))):
    os.execv(sys.argv[1], sys.argv[1:])
"""


def _peek(line):
    """One message's id, as text, and method, and whether it is an error."""
    try:
        message = json.loads(line)
        key = message.get("id")
        key = None if key is None else json.dumps(key)
        return key, message.get("method"), "error" in message
    except (ValueError, AttributeError, RecursionError):
        return None, None, False


def _nap(client_in, client_out, hello):
    """Become a bare Python until the client writes. Returns if it cannot."""
    bare = [sys.executable, "-I", "-S", "-c", NAP]
    again = [sys.executable, *sys.orig_argv[1:]]
    os.dup2(client_in, 0)
    os.dup2(client_out, 1)
    try:
        os.execve(sys.executable, bare + again, os.environb | {HELLO: hello})
    except (OSError, TypeError, ValueError):  # Python is gone or unknown.
        os.dup2(2, 1)  # Stray output must not reach the client.


def run(server, busy=lambda: False):
    """Run the server until the client hangs up, napping while it is idle.

    It passes on every message, to know when no request is open, and busy()
    says whether there is another reason to stay up. A cancelled request is
    never answered, so it keeps the server up: its work may still be going on.

    A client greets a server once, so a woken one is given that greeting again
    and its answer is kept back. A greeting the server refused is not repeated:
    Claude Code sends one of each protocol to a slow server, and the first to
    arrive settles which one is spoken.
    """
    if sys.platform == "win32":  # It cannot replace a process in place.
        return server.run()
    client_in, client_out = os.dup(0), os.dup(1)
    (inlet, to_server), (from_server, outlet) = os.pipe(), os.pipe()
    os.dup2(inlet, 0)
    os.dup2(outlet, 1)
    replay = os.environb.get(HELLO, b"").splitlines(keepends=True)
    hello = {_peek(line)[0]: line for line in replay}
    answered = set(hello) - {None}
    waiting, last = set(), time.monotonic()

    def inward():
        nonlocal last
        rest = bytearray()
        with os.fdopen(to_server, "wb") as server_in:
            server_in.writelines(replay)
            server_in.flush()
            while True:
                left = last + IDLE - time.monotonic()
                if select.select([client_in], [], [], max(0, left))[0]:
                    data = os.read(client_in, 65536)
                    if not data:
                        return
                    rest += data
                    if b"\n" in data:
                        *lines, rest = rest.split(b"\n")
                        for line in lines:
                            key, method, _ = _peek(line)
                            if method in GREETING:
                                hello[key] = line + b"\n"
                            if key and method not in (None, LISTEN):
                                waiting.add(key)
                    server_in.write(data)
                    server_in.flush()
                elif left > 0:  # Look again: the server may have written.
                    continue
                elif not (waiting or rest or busy()):
                    _nap(client_in, client_out, b"".join(hello.values()))
                last = time.monotonic()

    def outward():
        nonlocal last
        client = os.fdopen(client_out, "wb")
        for line in os.fdopen(from_server, "rb"):
            if line == b"\n":
                return
            key, method, refused = _peek(line)
            if key in answered and not method:
                answered.discard(key)
                continue
            if refused and key:
                hello.pop(key, None)
            client.write(line)
            client.flush()
            last = time.monotonic()
            if not method:
                waiting.discard(key)

    threading.Thread(target=inward, daemon=True).start()
    out = threading.Thread(target=outward, daemon=True)
    out.start()
    server.run()
    os.write(outlet, b"\n")  # Nothing comes after this blank line.
    out.join(5)
