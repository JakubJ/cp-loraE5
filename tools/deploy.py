#!/usr/bin/env python3
"""Push .py files from this repo to the board over the Adafruit Web Workflow.

Usage:
    python3 tools/deploy.py [--host HOST] [--password PASSWORD] [--files PATH...]

Defaults:
  --host     pico.local (overridable via PICO_HOST env var; the name is a
             leftover from the first board — pass the board's IP)
  --password read from local settings.toml (CIRCUITPY_WEB_API_PASSWORD), or prompt
  --files    all src/*.py, boot.py, then code.py

code.py always goes last, whatever order --files gives: every upload can
trigger an auto-reload, and a new code.py that runs against old modules
crashes to the >>> prompt, where later uploads no longer reload it.

Examples:
    python3 tools/deploy.py                            # default set, default host
    python3 tools/deploy.py --host 192.0.2.10          # explicit IP
    PICO_HOST=my-pico.local python3 tools/deploy.py    # via env
    python3 tools/deploy.py --files code.py            # upload one file
"""

import argparse
import base64
import getpass
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FILES = sorted(
    str(p.relative_to(ROOT)).replace(os.sep, "/") for p in (ROOT / "src").glob("*.py")
) + ["boot.py", "code.py"]


def upload_order(files):
    """Same files, with code.py moved to the end (stable for the rest)."""
    return sorted(files, key=lambda f: Path(f).as_posix() == "code.py")

# CircuitPython Web Workflow auth is quirky (see web_workflow.c around line 363):
#   1. At boot the firmware base64-encodes ":" + password into _api_password.
#   2. The Authorization header is compared verbatim to that base64 string.
# So we must send:  Authorization: Basic base64(":" + password)
# The "username" portion is therefore empty (the colon is the literal first byte).
AUTH_PREFIX = b":"


def _basic_auth_header(password):
    raw = AUTH_PREFIX + password.encode("utf-8")
    return "Basic " + base64.b64encode(raw).decode("ascii")


def read_password(host):
    """Read password from local settings.toml, else prompt."""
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


def probe(host, password, timeout=4):
    """Verify the workflow is reachable with this password. Exits on failure."""
    url = f"http://{host}/"
    req = urllib.request.Request(
        url, headers={"Authorization": _basic_auth_header(password)}
    )
    try:
        urllib.request.urlopen(req, timeout=timeout).read(256)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            sys.exit(f"auth failed at {url}: HTTP {e.code} — check password")
        sys.exit(f"workflow returned HTTP {e.code} at {url}: {e.reason}")
    except urllib.error.URLError as e:
        sys.exit(f"cannot reach {host}: {e.reason}")


def wait_for_workflow(host, password, attempts=20, gap=2.0):
    """Poll the workflow until it responds (for boards that are rebooting).

    Returns silently on first 200; sys.exits on persistent auth failure or unreachable.
    """
    import time as _time
    auth = _basic_auth_header(password)
    url = f"http://{host}/"
    for i in range(1, attempts + 1):
        try:
            req = urllib.request.Request(url, headers={"Authorization": auth})
            urllib.request.urlopen(req, timeout=3).read(64)
            print(f"  workflow up after {i} attempt(s)")
            return
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                sys.exit(f"auth failed at {url}: HTTP {e.code} — check password")
        except (urllib.error.URLError, TimeoutError, OSError):
            pass
        _time.sleep(gap)
    sys.exit(f"workflow never came up at {host} after {attempts} attempts")


def upload(host, password, local_path, remote_path=None):
    """PUT a file to /fs/<remote_path>. Uses PUT (Web Workflow's accepted write verb).

    `local_path` is the absolute path on the host filesystem; we strip it down to
    a path relative to ROOT so the URL is /fs/<repo-relative>, not /fs/<absolute>.
    The board's /fs/ paths must be relative to the CIRCUITPY root.
    """
    if remote_path is None:
        remote_path = str(local_path.relative_to(ROOT)).replace(os.sep, "/")
    url = f"http://{host}/fs/{remote_path}"
    data = local_path.read_bytes()
    req = urllib.request.Request(
        url,
        data=data,
        method="PUT",  # Web Workflow allows GET, OPTIONS, PUT, DELETE, MOVE — not POST
        headers={
            "Authorization": _basic_auth_header(password),
            "Content-Type": "application/octet-stream",
        },
    )
    try:
        urllib.request.urlopen(req, timeout=10).read()
    except urllib.error.HTTPError as e:
        sys.exit(f"upload failed: HTTP {e.code} {e.reason} for {remote_path}")
    except urllib.error.URLError as e:
        sys.exit(f"upload failed: {e.reason} for {remote_path}")
    except OSError as e:
        # Connection reset / timeout mid-transfer: the file on the board may be
        # truncated, and the files after it were not sent at all.
        sys.exit(
            f"upload failed: {type(e).__name__}: {e} for {remote_path}. "
            f"The board may hold a partial {remote_path}; re-run the deploy."
        )
    print(f"  uploaded {remote_path} ({len(data):>5} bytes)")


def mkdir(host, password, dir_path):
    """Create a directory on the board (and any missing parents) via PUT to /fs/<dir>/.

    The Web Workflow treats a path ending in '/' as a directory creation request
    and walks up with mkdir_parents; it returns 201 Created or 204 No Content.
    We treat 409 (USB MSC active) and 404 as fatal here so the failure surfaces.
    """
    url = f"http://{host}/fs/{dir_path}/"
    req = urllib.request.Request(
        url,
        data=b"",
        method="PUT",
        headers={
            "Authorization": _basic_auth_header(password),
            "Content-Type": "application/octet-stream",
        },
    )
    try:
        r = urllib.request.urlopen(req, timeout=10)
        print(f"  mkdir    {dir_path}/ ({r.status})")
    except urllib.error.HTTPError as e:
        if e.code == 409:
            sys.exit(
                f"mkdir blocked: USB MSC active on {dir_path}/. "
                f"Eject the CIRCUITPY drive and retry."
            )
        sys.exit(f"mkdir failed: HTTP {e.code} {e.reason} for {dir_path}/")
    except urllib.error.URLError as e:
        sys.exit(f"mkdir failed: {e.reason} for {dir_path}/")


def unique_parent_dirs(files):
    """Return the set of directories we need to create, ordered shallow -> deep."""
    seen = set()
    out = []
    for f in files:
        rel = Path(f).parent
        if rel == Path("."):
            continue
        parts = rel.parts
        for i in range(1, len(parts) + 1):
            sub = "/".join(parts[:i])
            if sub not in seen:
                seen.add(sub)
                out.append(sub)
    return out


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--host", default=os.environ.get("PICO_HOST", "pico.local"))
    ap.add_argument(
        "--password", default=None,
        help="Web API password (default: read from local settings.toml or prompt)",
    )
    ap.add_argument(
        "--files", nargs="*", default=None,
        help=f"Files to upload (default: {' '.join(DEFAULT_FILES)})",
    )
    ap.add_argument(
        "--no-probe", action="store_true",
        help="Skip the reachability/auth probe before uploading",
    )
    args = ap.parse_args()

    files = upload_order(args.files or DEFAULT_FILES)
    missing = [f for f in files if not (ROOT / f).exists()]
    if missing:
        sys.exit(f"missing local files: {missing}")

    password = args.password or read_password(args.host)

    if not args.no_probe:
        print(f"Probing http://{args.host}/ (with wait)...")
        wait_for_workflow(args.host, password)

    parent_dirs = unique_parent_dirs(files)
    if parent_dirs:
        print(f"Creating {len(parent_dirs)} directory(ies):")
        for d in parent_dirs:
            mkdir(args.host, password, d)

    print(f"Deploying {len(files)} file(s) to http://{args.host}/ :")
    for f in files:
        upload(args.host, password, ROOT / f)
    print("Done. The board auto-reloads code.py in ~3 s (a reload is a new LoRaWAN join).")


if __name__ == "__main__":
    main()
