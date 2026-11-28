#!/usr/bin/env python3
"""Uplink timing report from the TTN Storage Integration.

Shows how well a node keeps its uplink period, using the times at which
TTN received the uplinks (the board can't measure its own sleep clock):

* sessions (a new dev_addr = a join) and lost frame counters,
* the mean interval and its spread, and a histogram,
* the phase against an ideal grid of `--period` seconds, hour by hour:
  jitter that does not accumulate stays flat, a clock error shows as a
  steady slope,
* per local hour: mean interval and chip temperature,
* the LORA_SLEEP_CLOCK_PPM that would centre the grid, given the value the
  board runs with now (`--ppm`),
* uplink airtime over the last 24 h of the data.

Usage (from the repo root):

    python3 tools/uplink_report.py --app <app-id> --hours 24 \\
        --anchor-fcnt 3 --ppm 12760

--anchor-fcnt: the first uplink that is on the deep-sleep grid. After a
power-on in deep_sleep that is fcnt 3 (fcnt 0-2 fall in the 10-minute Wi-Fi
window, and the first sleep after the window is timed from the window).
Default: the first uplink of the newest session.

Needs a TTN API key with read rights on the application's Storage
Integration, from `TTN_API_KEY` in the local settings.toml (or $TTN_API_KEY).
That key is host-only: never put it in the board's settings.toml. The
Storage Integration keeps a limited history, so run this within a day or
two of the period you want.

Stdlib only, like the other tools.
"""

import argparse
import datetime as dt
import json
import os
import re
import statistics
import sys
import urllib.parse
import urllib.request

SETTINGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                        "settings.toml")


def setting(name):
    """A value from the env or the local settings.toml, else None."""
    if os.environ.get(name):
        return os.environ[name]
    try:
        text = open(SETTINGS, encoding="utf-8").read()
    except OSError:
        return None
    m = re.search(r'^\s*%s\s*=\s*"([^"]*)"' % re.escape(name), text, re.M)
    return m.group(1) if m else None


def parse_time(ts):
    """TTN's RFC 3339 timestamp (nanoseconds, Z) as an aware UTC datetime."""
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?Z$", ts)
    micro = int((m.group(2) or "0")[:6].ljust(6, "0"))
    t = dt.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S")
    return t.replace(microsecond=micro, tzinfo=dt.timezone.utc)


def fetch(args, key):
    base = "https://%s.cloud.thethings.network/api/v3/as/applications/%s" % (
        args.cluster, urllib.parse.quote(args.app))
    if args.device:
        base += "/devices/" + urllib.parse.quote(args.device)
    url = base + "/packages/storage/uplink_message?" + urllib.parse.urlencode(
        {"after": args.after.strftime("%Y-%m-%dT%H:%M:%SZ")})
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=120) as resp:
        body = resp.read().decode()
    rows = []
    for line in body.splitlines():
        line = line.strip()
        if line.startswith("data:"):
            line = line[5:].strip()
        if not line.startswith("{"):
            continue
        d = json.loads(line).get("result", {})
        u = d.get("uplink_message", {})
        if "f_cnt" not in u and not u.get("frm_payload"):
            continue
        dec = u.get("decoded_payload") or {}
        lora = u.get("settings", {}).get("data_rate", {}).get("lora", {})
        rows.append({
            "t": parse_time(d["received_at"]),
            "dev": d.get("end_device_ids", {}).get("device_id"),
            "addr": d.get("end_device_ids", {}).get("dev_addr"),
            "fcnt": u.get("f_cnt", 0),
            "temp": dec.get("temperature_1"),
            "sf": lora.get("spreading_factor"),
            "air": float(u.get("consumed_airtime", "0s").rstrip("s") or 0),
            "rssi": [g.get("rssi") for g in u.get("rx_metadata", [])],
        })
    rows.sort(key=lambda r: r["t"])
    return rows


def loc(t):
    return t.astimezone().strftime("%d.%m %H:%M:%S")


def report(rows, args):
    devs = sorted({r["dev"] for r in rows})
    if len(devs) > 1:
        sys.exit("several devices %s: pass --device" % devs)
    print("device %s: %d uplinks, %s .. %s (local time)" % (
        devs[0], len(rows), loc(rows[0]["t"]), loc(rows[-1]["t"])))

    # Sessions: a new dev_addr means the node joined again.
    sessions = []
    for r in rows:
        if not sessions or sessions[-1][0]["addr"] != r["addr"]:
            sessions.append([])
        sessions[-1].append(r)
    print("\nsessions (each one after the first = a join):")
    for s in sessions:
        lost = [f for f in range(s[0]["fcnt"], s[-1]["fcnt"])
                if f not in {r["fcnt"] for r in s}]
        print("  %s  %3d uplinks  fcnt %d..%d  %s .. %s  lost fcnt: %s" % (
            s[0]["addr"], len(s), s[0]["fcnt"], s[-1]["fcnt"],
            loc(s[0]["t"]), loc(s[-1]["t"]), lost or "none"))

    s = sessions[-1]
    anchor_fcnt = s[0]["fcnt"] if args.anchor_fcnt is None else args.anchor_fcnt
    s = [r for r in s if r["fcnt"] >= anchor_fcnt]
    if len(s) < 2 or s[0]["fcnt"] != anchor_fcnt:
        sys.exit("anchor fcnt %d not in the newest session" % anchor_fcnt)
    a, last = s[0], s[-1]
    print("\nnewest session from fcnt %d (%s):" % (anchor_fcnt, loc(a["t"])))

    gaps = [((q["t"] - p["t"]).total_seconds(), q)
            for p, q in zip(s, s[1:]) if q["fcnt"] == p["fcnt"] + 1]
    ds = [g for g, _ in gaps]
    print("  intervals: n=%d mean %.3f s median %.2f stdev %.2f min %.2f max %.2f" % (
        len(ds), statistics.mean(ds), statistics.median(ds),
        statistics.pstdev(ds), min(ds), max(ds)))
    lo, hi = int(min(ds)), int(max(ds))
    scale = max(1, max(sum(1 for d in ds if b <= d < b + 1)
                       for b in range(lo, hi + 1)) // 50)
    for b in range(lo, hi + 1):
        c = sum(1 for d in ds if b <= d < b + 1)
        print("    %d-%d s %4d %s" % (b, b + 1, c, "#" * (c // scale)))

    # Phase against an ideal grid: fcnt counts periods, lost uplinks included.
    per_hour = max(1, round(3600 / args.period))
    print("\n  phase = arrival - (anchor + %d s x periods), every hour:" % args.period)
    for r in s:
        n = r["fcnt"] - anchor_fcnt
        if n % per_hour == 0:
            ph = (r["t"] - a["t"]).total_seconds() - n * args.period
            temp = "%5.1f C" % r["temp"] if r["temp"] is not None else ""
            print("    fcnt %4d  %s  %+7.1f s  %s" % (r["fcnt"], loc(r["t"]), ph, temp))
    n = last["fcnt"] - anchor_fcnt
    span = (last["t"] - a["t"]).total_seconds()
    real = span / n
    err_ppm = (real / args.period - 1) * 1e6
    print("  over %d periods (%.1f h): %.3f s per period, drift %+.1f s total, "
          "%+.1f s/h, %+.0f ppm" % (n, span / 3600, real, span - n * args.period,
                                    (span - n * args.period) / span * 3600, err_ppm))
    if args.ppm is not None:
        # The board sleeps period * (1 + ppm) on its own clock; that clock
        # runs (1 + e) fast, so real = period * (1 + ppm) / (1 + e).
        e = args.period * (1 + args.ppm / 1e6) / real - 1
        print("  sleep clock: %.0f ppm fast -> LORA_SLEEP_CLOCK_PPM = \"%d\" "
              "would centre the grid (now %d)" % (e * 1e6, round(e * 1e6, -1),
                                                  args.ppm))

    # Per local hour of the day: mean interval and chip temperature.
    by = {}
    for g, q in gaps:
        by.setdefault(q["t"].astimezone().hour, []).append((g, q["temp"]))
    print("\n  local hour   n  mean s    min     max    temp")
    for h in sorted(by, key=lambda h: (h - a["t"].astimezone().hour) % 24):
        v = by[h]
        g = [x for x, _ in v]
        temps = [t for _, t in v if t is not None]
        print("    %02d       %3d  %.2f  %.2f  %.2f  %s" % (
            h, len(v), statistics.mean(g), min(g), max(g),
            "%.1f" % statistics.mean(temps) if temps else "-"))
    pairs = [(q["temp"], g) for g, q in gaps if q["temp"] is not None]
    if len(pairs) > 2 and statistics.pstdev(p[0] for p in pairs) > 0:
        xs, ys = zip(*pairs)
        mx, my = statistics.mean(xs), statistics.mean(ys)
        cov = sum((x - mx) * (y - my) for x, y in pairs) / len(pairs)
        r = cov / (statistics.pstdev(xs) * statistics.pstdev(ys))
        print("  interval vs chip temperature: r = %.2f, %+.3f s per degC "
              "(temp %.1f..%.1f)" % (r, cov / statistics.pvariance(xs),
                                     min(xs), max(xs)))

    since = rows[-1]["t"] - dt.timedelta(hours=24)
    print("\nuplink airtime in the last 24 h of data: %.2f s (SF %s); joins not "
          "included" % (sum(r["air"] for r in rows if r["t"] > since),
                        sorted({r["sf"] for r in rows if r["sf"]})))


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--app", default=setting("TTN_APP_ID"),
                   help="TTN application ID (default: TTN_APP_ID)")
    p.add_argument("--device", default=setting("TTN_DEVICE_ID"),
                   help="TTN device ID (default: TTN_DEVICE_ID; needed if the "
                        "application has several devices)")
    p.add_argument("--cluster", default="eu1")
    when = p.add_mutually_exclusive_group()
    when.add_argument("--after", help="start, UTC, e.g. 2026-11-25T12:30:00Z")
    when.add_argument("--hours", type=float, default=24,
                      help="start this many hours ago (default 24)")
    p.add_argument("--period", type=int, default=300,
                   help="LORA_UPLINK_PERIOD_SECONDS (default 300)")
    p.add_argument("--anchor-fcnt", type=int,
                   help="first uplink on the deep-sleep grid (deep_sleep "
                        "after a power-on: 3)")
    p.add_argument("--ppm", type=int,
                   help="LORA_SLEEP_CLOCK_PPM the board runs with")
    args = p.parse_args()
    if not args.app:
        p.error("--app or TTN_APP_ID is required")
    if args.after:
        args.after = parse_time(args.after.rstrip("Z") + "Z")
    else:
        args.after = (dt.datetime.now(dt.timezone.utc)
                      - dt.timedelta(hours=args.hours))
    key = setting("TTN_API_KEY")
    if not key:
        sys.exit("no TTN_API_KEY in the local settings.toml or the environment")
    rows = fetch(args, key)
    if len(rows) < 2:
        sys.exit("only %d uplinks since %s" % (len(rows), args.after))
    report(rows, args)


if __name__ == "__main__":
    main()
