"""A request that announces a body and never sends it must not hold a worker
slot forever.

serve-http sheds load past `max_concurrent` handlers (a 503), which assumes
slots come back. The handler had no socket timeout, so a connection that
sent `Content-Length` and then stalled — a crashed upload, a laptop that
slept mid-request, anyone on loopback — blocked in rfile.read() for good.
Sixteen of them and the whole server answered 503 until it was restarted.
"""
from __future__ import annotations

import selectors
import socket
import sys
import threading
import time
from types import SimpleNamespace

import pytest

import loci.http_api as http_api
from loci.http_api import Audit, _make_handler

HEALTHY = 401          # /health without credentials

# The two timing tests below probe the server while it is shedding. On the
# Windows loopback a shed connection is reset by the OS (it is closed with
# the request unread), and in roughly one run in five a handler serving a
# later probe then sat in sendall until the stalled client closed — an
# artifact of the probe traffic, not of the timeout under test: in every
# such run the 408 still arrived at 0.51 s and the stalled handler had
# ended. The timeout itself is pinned everywhere by the test above.
unreliable_on_windows_loopback = pytest.mark.skipif(
    sys.platform == "win32",
    reason="shed-connection resets on the Windows loopback make the probe timing unreliable")


def _probe(port: int):
    """The status /health answers with, or None when the server shed the
    connection. A shed connection is closed with the request unread, which
    the OS turns into a reset rather than a clean close — so "no reply" and
    "503" both mean the slot was taken."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
            s.sendall(b"GET /health HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
            data = b""
            while b"\r\n" not in data:
                chunk = s.recv(200)
                if not chunk:
                    break
                data += chunk
    except OSError:
        return None
    return int(data.split(b" ")[1]) if data.startswith(b"HTTP/") else None


def _slot_taken(port: int) -> bool:
    return _probe(port) != HEALTHY


def _wait_for_slot(port: int, seconds: float) -> tuple[bool, list]:
    """Poll until a probe gets through to /health — and say what the probes
    that did not got (503: shed; None: reset; anything else).

    The probe that gets through is the evidence; none follows it at once.
    The server has one slot here, and a handler that has answered is still
    winding down — releasing the slot is its last step — for a moment after
    the client has read the reply. A second probe sent in that moment is
    shed by the first one's own handler and reads as "still held", though
    the stalled request gave its slot back long before. It did so once on a
    Linux runner: the loop above had just seen the slot free, and the probe
    the assertion itself sent was refused."""
    seen = []
    deadline = time.time() + seconds
    while time.time() < deadline:
        got = _probe(port)
        if got == HEALTHY:
            return True, seen
        seen.append(got)
        time.sleep(0.1)
    return False, seen


@pytest.fixture
def one_slot_server(tmp_path, monkeypatch):
    cfg = SimpleNamespace(memories={"path": str(tmp_path / "mem")},
                          http={"icons": str(tmp_path), "local_admin": False})
    monkeypatch.setattr("loci.harness.load_harnesses", lambda _: [])
    handler = _make_handler(SimpleNamespace(), cfg,
                            [{"token": "t", "role": "admin", "label": "t"}], Audit())
    monkeypatch.setattr(handler, "timeout", 0.5)                  # the shipped value is 60 s
    monkeypatch.setattr(http_api.Server, "max_concurrent", 1)     # makes the slot visible
    server = http_api.Server(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server, handler
    finally:
        server.shutdown()
        server.server_close()


def _wait_readable(sock: socket.socket, seconds: float) -> bool:
    # select.select() raises when the fd number exceeds FD_SETSIZE (1024),
    # which a long test session reaches. poll/kqueue do not have that limit.
    with selectors.DefaultSelector() as sel:
        sel.register(sock, selectors.EVENT_READ)
        ready = sel.select(seconds)
    return bool(ready)


def test_the_shipped_handler_has_a_socket_timeout(tmp_path, monkeypatch):
    monkeypatch.setattr("loci.harness.load_harnesses", lambda _: [])
    cfg = SimpleNamespace(memories={"path": str(tmp_path / "mem")},
                          http={"icons": str(tmp_path)})
    handler = _make_handler(SimpleNamespace(), cfg,
                            [{"token": "t", "role": "admin", "label": "t"}], Audit())
    assert handler.timeout and handler.timeout >= 30, \
        "no socket timeout: a stalled peer holds its worker slot forever"


@unreliable_on_windows_loopback
def test_a_stalled_body_is_answered_and_gives_its_slot_back(one_slot_server):
    server, handler = one_slot_server
    port = server.server_address[1]

    stall = socket.create_connection(("127.0.0.1", port), timeout=10)
    try:
        stall.sendall(b"POST /search HTTP/1.1\r\nHost: x\r\nContent-Length: 500\r\n\r\n{")
        time.sleep(0.3)
        assert _slot_taken(port), "the stalled request should be holding the only slot"

        # the server gives up on the body and says so, instead of waiting forever
        assert _wait_readable(stall, 10), \
            f"no answer after 10s: the body read did not time out (Handler.timeout={handler.timeout})"
        reply = stall.recv(200)
        assert b" 408 " in reply

        freed, shed = _wait_for_slot(port, 5)       # …and the slot comes back with it
        assert freed, ("slot still held after the stalled body was answered; "
                       f"the probes got {shed[-5:]}")
    finally:
        stall.close()


@unreliable_on_windows_loopback
def test_an_idle_connection_does_not_hold_its_slot(one_slot_server):
    server, _ = one_slot_server
    port = server.server_address[1]
    idle = socket.create_connection(("127.0.0.1", port), timeout=10)
    try:
        idle.sendall(b"GET /health HTTP/1.1\r\nHost: x\r\n")     # headers never finished
        time.sleep(0.3)
        assert _slot_taken(port)

        freed, shed = _wait_for_slot(port, 5)
        assert freed, f"slot still held after the idle connection timed out; the probes got {shed[-5:]}"
    finally:
        idle.close()
