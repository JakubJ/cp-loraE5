#!/usr/bin/env python3
"""Push .py files from this repo to the Pico 2W over the Adafruit Web Workflow.

Usage:
    python3 tools/deploy.py [--host HOST] [--password PASSWORD] [--files PATH...]

Defaults:
  --host     pico.local (overridable via PICO_HOST env var)
  --password read from local settings.toml (CIRCUITPY_WEB_API_PASSWORD), or prompt
  --files    code.py, boot.py, plus all src/*.py

Examples:
    python3 tools/deploy.py                            # default set, default host
    python3 tools/deploy.py --host 172.26.25.121       # explicit IP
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
DEFAULT_FILES = ["code.py", "boot.py"] + sorted(
    str(p.relative_to(ROOT)) for p in (ROOT / "src").glob("*.py")
)

# Web Workflow accepts any non-empty username with the correct password.
# "picoweb" is the conventional choice used by Adafruit's examples.
AUTH_USER = "picoweb"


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
    auth = base64.b64encode(f"{AUTH_USER}:{password}".encode()).decode()
    req = urllib.request.Request(
        url, headers={"Authorization": f"Basic {auth}"}
    )
    try:
        urllib.request.urlopen(req, timeout=timeout).read(256)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            sys.exit(f"auth failed at {url}: HTTP {e.code} — check password")
        sys.exit(f"workflow returned HTTP {e.code} at {url}: {e.reason}")
    except urllib.error.URLError as e:
        sys.exit(f"cannot reach {host}: {e.reason}")


def upload(host, password, local_path, remote_path=None):
    remote_path = remote_path or str(local_path).replace(os.sep, "/")
    url = f"http://{host}/fs/{remote_path}"
    data = local_path.read_bytes()
    auth = base64.b64encode(f"{AUTH_USER}:{password}".encode()).decode()
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Authorization": f"Basic {auth}",
            "Content-Type": "application/octet-stream",
        },
    )
    try:
        urllib.request.urlopen(req, timeout=10).read()
    except urllib.error.HTTPError as e:
        sys.exit(f"upload failed: HTTP {e.code} {e.reason} for {remote_path}")
    except urllib.error.URLError as e:
        sys.exit(f"upload failed: {e.reason} for {remote_path}")
    print(f"  uploaded {remote_path} ({len(data):>5} bytes)")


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

    files = args.files or DEFAULT_FILES
    missing = [f for f in files if not (ROOT / f).exists()]
    if missing:
        sys.exit(f"missing local files: {missing}")

    password = args.password or read_password(args.host)

    if not args.no_probe:
        print(f"Probing http://{args.host}/ ...")
        probe(args.host, password)

    print(f"Deploying {len(files)} file(s) to http://{args.host}/ :")
    for f in files:
        upload(args.host, password, ROOT / f)
    print("Done. The Pico auto-reloads code.py in ~3 s.")


if __name__ == "__main__":
    main()
