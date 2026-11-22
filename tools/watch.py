#!/usr/bin/env python3
"""Watch the CP REPL over WebSocket, auto-reconnecting on EOF.

CP closes the WS ~0.4s after the last byte (whether we sent anything or not).
So we open, drain everything available until EOF, reopen, repeat — like tail -f.
"""

import argparse
import os
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import repl as r


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default=os.environ.get("PICO_HOST", "pico.local"))
    ap.add_argument("--password", default=None)
    ap.add_argument("--seconds", type=float, default=60.0,
                    help="total wall-clock budget (0 = forever)")
    ap.add_argument("--quiet", action="store_true",
                    help="don't print the title on each reconnect")
    args = ap.parse_args()
    r.fix_stdout()

    pw = args.password or r.read_password(args.host)
    end_at = None if args.seconds == 0 else time.monotonic() + args.seconds
    print(f"[watch] {args.host}:{80}/cp/serial/  budget={args.seconds}s", flush=True)

    while end_at is None or time.monotonic() < end_at:
        try:
            sock = r.open_ws(args.host, pw)
        except Exception as e:
            print(f"[watch] connect fail: {e}", flush=True)
            time.sleep(1.0)
            continue
        if not args.quiet:
            sys.stdout.write(f"[watch] connected at t={time.monotonic():.1f}\n")
            sys.stdout.flush()
        # Drain until EOF
        while True:
            sock.settimeout(0.5)
            try:
                f = r.read_frame(sock)
            except socket.timeout:
                break
            except (ConnectionError, OSError):
                break
            if f is None:
                break
            fin, op, data = f
            if op == 0x9:
                r.send_frame(sock, data, opcode=0xA)
                continue
            if op == 0x8:
                break
            if op == 0x1:
                sys.stdout.write(data.decode("utf-8", errors="replace").replace("\r", ""))
                sys.stdout.flush()
        try:
            sock.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()