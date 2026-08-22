#!/usr/bin/env python3
"""Connect to the CircuitPython REPL over the Web Workflow WebSocket.

Uses raw sockets + manual WebSocket frame parsing because:
  - `websockets` (v13+) rejects frames containing non-UTF-8 bytes (CP sends
    ANSI/OSC escapes like ESC ] 0 ; in the window-title frame).
  - `websocket-client` (sync) raised WebSocketPayloadException on CP's
    fragmented title frames.

A 30-line raw WS client is more reliable than fighting both libraries.

CP WS lifecycle (10.2.1, Pico 2W):
  - Server sends the window-title as a sequence of small text frames (OSC).
  - Then it idles for ~0.4s. If we don't send anything, server closes.
  - If we send a frame (e.g. `print(1+1)\\r`), server echoes char-by-char
    then prints the result + next prompt, then closes again.
  - So: send immediately after handshake, read frames, exit.

Usage:
  tools/repl.py                           # show title, exit
  tools/repl.py --send 'print(1+1)'       # run a command, show result, exit
  tools/repl.py --reload                  # Ctrl-D; restart code.py, show banner
  tools/repl.py --seconds 30 --keep-open  # stay connected, send again on idle
"""

import argparse
import base64
import getpass
import os
import re
import socket
import ssl
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUTH_PREFIX = b":"


def read_password(host):
    candidate = ROOT / "settings.toml"
    if candidate.exists():
        for line in candidate.read_text().splitlines():
            m = re.match(r'\s*CIRCUITPY_WEB_API_PASSWORD\s*=\s*"(.*)"\s*$', line)
            if m:
                return m.group(1)
    pw = getpass.getpass(f"Web API password for {host}: ")
    if not pw:
        sys.exit("password required")
    return pw


def auth_header(password):
    return "Basic " + base64.b64encode(AUTH_PREFIX + password.encode()).decode()


def open_ws(host, password, port=80, use_tls=False):
    """Open a TCP connection and complete the WebSocket handshake to /cp/serial/."""
    if use_tls:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        sock = ctx.wrap_socket(socket.create_connection((host, port), timeout=5),
                               server_hostname=host)
    else:
        sock = socket.create_connection((host, port), timeout=5)

    key = b"dGhlIHNhbXBsZSBub25jZQ=="
    auth = auth_header(password)
    req = (
        f"GET /cp/serial/ HTTP/1.1\r\n"
        f"Host: {host}\r\n"
        f"Upgrade: websocket\r\n"
        f"Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key.decode()}\r\n"
        f"Sec-WebSocket-Version: 13\r\n"
        f"Authorization: {auth}\r\n"
        f"\r\n"
    ).encode()
    sock.sendall(req)

    sock.settimeout(5)
    data = b""
    while b"\r\n\r\n" not in data and len(data) < 4096:
        c = sock.recv(1024)
        if not c:
            raise RuntimeError("server closed during handshake")
        data += c
    first_line = data.split(b"\r\n", 1)[0]
    if b" 101 " not in first_line:
        raise RuntimeError(f"WS upgrade failed: {first_line!r}")

    sock.settimeout(2)
    return sock


def read_frame(sock):
    """Read one WS frame. Returns (fin, opcode, payload) or None on EOF."""
    hdr = b""
    while len(hdr) < 2:
        b = sock.recv(1)
        if not b:
            return None
        hdr += b
    b1, b2 = hdr[0], hdr[1]
    fin = (b1 >> 7) & 1
    opcode = b1 & 0x0f
    masked = (b2 >> 7) & 1
    plen = b2 & 0x7f
    if plen == 126:
        plen = struct.unpack("!H", sock.recv(2))[0]
    elif plen == 127:
        plen = struct.unpack("!Q", sock.recv(8))[0]
    mask = sock.recv(4) if masked else b""
    payload = b""
    while len(payload) < plen:
        chunk = sock.recv(min(plen - len(payload), 4096))
        if not chunk:
            break
        payload += chunk
    if mask and payload:
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return fin, opcode, payload


def send_frame(sock, payload, opcode=0x1):
    """Send a (masked, client-side) WS frame."""
    mask = os.urandom(4)
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    hdr = bytes([0x80 | opcode])
    plen = len(payload)
    if plen < 126:
        hdr += bytes([0x80 | plen])
    elif plen < 65536:
        hdr += bytes([0x80 | 126]) + struct.pack("!H", plen)
    else:
        hdr += bytes([0x80 | 127]) + struct.pack("!Q", plen)
    sock.sendall(hdr + mask + masked)


def send_text(sock, text):
    """Send a text frame — caller adds \\r for Enter."""
    send_frame(sock, text.encode())


def render(payload):
    """Render a TEXT-frame payload: keep ANSI, drop \\r (we re-add via \\n)."""
    sys.stdout.write(payload.decode("utf-8", errors="replace").replace("\r", ""))
    sys.stdout.flush()


def send_then_drain(sock, send_specs, total_seconds):
    """Connect, send each command immediately after handshake, read until EOF or
    deadline. Each spec is (label, payload_bytes_or_str).

    CP closes after each response; we reopen for each command.
    """
    end_at = time.monotonic() + total_seconds
    for label, payload in send_specs:
        if time.monotonic() >= end_at:
            break
        try:
            sock = open_ws(args_host_placeholder := os.environ.get("PICO_HOST", "pico.local"),
                           read_password(args_host_placeholder))
        except Exception as e:
            print(f"[repl] {label}: {e}", flush=True)
            continue
        print(f"[repl] >>> {label}", flush=True)
        if isinstance(payload, str):
            send_text(sock, payload)
        else:
            send_frame(sock, payload)
        deadline = min(end_at, time.monotonic() + 6.0)
        while time.monotonic() < deadline:
            sock.settimeout(0.6)
            try:
                f = read_frame(sock)
            except (socket.timeout, OSError):
                break
            if f is None:
                break
            fin, op, data = f
            if op == 0x9:  # PING
                send_frame(sock, data, opcode=0xA)
                continue
            if op == 0x8:  # CLOSE
                break
            if op == 0x1:
                render(data)
        try:
            sock.close()
        except Exception:
            pass


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--host", default=os.environ.get("PICO_HOST", "pico.local"))
    ap.add_argument("--password", default=None)
    ap.add_argument("--port", type=int, default=80)
    ap.add_argument("--seconds", type=float, default=8.0,
                    help="total wall-clock budget")
    ap.add_argument("--send", action="append", default=[],
                    metavar="CMD",
                    help="Send this command (\\r appended). Repeat for multiple.")
    ap.add_argument("--reload", action="store_true",
                    help="Send Ctrl-D (reload code.py).")
    args = ap.parse_args()

    pw = args.password or read_password(args.host)
    host = args.host

    specs = []
    if args.reload:
        specs.append(("Ctrl-D", b"\x04"))
    for cmd in args.send:
        specs.append((cmd, cmd + "\r"))

    if not specs:
        # No command: just connect, print title, exit.
        print(f"[repl] connecting to ws://{host}:{args.port}/cp/serial/", flush=True)
        try:
            sock = open_ws(host, pw, port=args.port)
        except Exception as e:
            sys.exit(f"[repl] {e}")
        print("[repl] connected", flush=True)
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            sock.settimeout(0.5)
            try:
                f = read_frame(sock)
            except (socket.timeout, OSError):
                break
            if f is None:
                break
            fin, op, payload = f
            if op == 0x9:
                send_frame(sock, payload, opcode=0xA)
                continue
            if op == 0x8:
                break
            if op == 0x1:
                render(payload)
        try:
            sock.close()
        except Exception:
            pass
        return

    # We have commands. CP closes the WS ~0.4s after the last activity. To send
    # multiple commands in sequence (e.g. Ctrl-D then print()), we open one WS,
    # send the first command, drain. If Ctrl-D was used, CP closes the WS to
    # do soft-reload; we then open a fresh WS for the next command.
    end_at = time.monotonic() + args.seconds
    print(f"[repl] connecting ({len(specs)} commands)", flush=True)
    sock = None
    for label, payload in specs:
        if time.monotonic() >= end_at:
            break
        # (Re)open WS for this command
        try:
            sock = open_ws(host, pw, port=args.port)
        except Exception as e:
            print(f"[repl] connect failed: {e}", flush=True)
            continue
        print(f"[repl] >>> {label}", flush=True)
        if isinstance(payload, str):
            send_text(sock, payload)
        else:
            send_frame(sock, payload)
        # Drain until EOF (CP finishes each response then closes for the next).
        # For Ctrl-D specifically, EOF/CLOSE is expected and tells us the
        # soft-reload completed — open a fresh WS for the next spec.
        deadline = min(end_at, time.monotonic() + 6.0)
        while time.monotonic() < deadline:
            sock.settimeout(0.5)
            try:
                f = read_frame(sock)
            except (socket.timeout, OSError):
                break
            if f is None:
                break
            fin, op, data = f
            if op == 0x9:
                send_frame(sock, data, opcode=0xA)
                continue
            if op == 0x8:
                break
            if op == 0x1:
                render(data)
        try:
            sock.close()
        except Exception:
            pass
    # Final open WS for a brief title read (already done above for the last spec).


if __name__ == "__main__":
    main()