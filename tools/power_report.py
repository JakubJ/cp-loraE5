#!/usr/bin/env python3
"""Current profile of the deep-sleep cycle from a USB power-meter log.

Reads the SQLite export of a USB-C power meter (table `pd_chart`: Time in s,
VBUS in V, IBUS in A, ~100 samples/s; the POWER-Z PC software writes this
format), finds the wake-ups, splits each into phases, prints per-phase
durations, currents and charge, and draws two consecutive wake-ups as an SVG
for the README.

    python3 tools/power_report.py docs/pd.sqlite --svg docs/power-cycle.svg

Phases are found from the current alone (no timestamps from the board):

    boot     first sample >= 3 mA until the current first passes 80 mA
    wifi     the firmware's Wi-Fi association (CIRCUITPY_WIFI_SSID set),
             until the current drops below 40 mA (code.py switches Wi-Fi off)
    code     code.py with Wi-Fi off, ~58 mA; holds the LoRa TX (samples
             > 100 mA, ~50 ms)
    tail     the ~90 mA step before deep sleep, until the current stays
             below 3 mA

Stdlib only, like the other tools.
"""

import argparse
import sqlite3
import statistics
import sys

WAKE_MA = 3          # above this the board is awake (meter resolution: 1 mA)
QUIET_S = 60         # a wake follows at least this long below WAKE_MA


def load(path):
    db = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    rows = db.execute("SELECT Time, VBUS, IBUS FROM pd_chart ORDER BY rowid").fetchall()
    return [r[0] for r in rows], [r[1] for r in rows], [r[2] * 1000 for r in rows]


def charge(T, I, a, b):
    """mA*s between sample indices a and b (trapezoid)."""
    return sum((T[k + 1] - T[k]) * (I[k] + I[k + 1]) / 2 for k in range(a, b))


def wakes(T, I):
    """Indices of the first sample of each wake."""
    out, quiet_since = [], None
    for k, i in enumerate(I):
        if i < WAKE_MA:
            if quiet_since is None:
                quiet_since = T[k]
        else:
            if quiet_since is not None and T[k] - quiet_since > QUIET_S:
                out.append(k)
            quiet_since = None
    return out


def phases(T, I, s):
    """Phase boundaries (sample indices) of the wake starting at s, or None."""
    try:
        k = s
        while I[k] < 80:
            k += 1
        wifi = k
        k = wifi + int(3 / 0.01)
        while I[k] > 40:
            k += 1
        code = k
        k = code + int(5 / 0.01)
        while not (I[k] > 90 and statistics.mean(I[k:k + 20]) > 90):
            k += 1
        tail = k
        while not all(x < WAKE_MA for x in I[k:k + 100]):
            k += 1
        end = k
    except IndexError:
        return None
    if T[end] - T[s] > 40:          # not a normal wake (window, glitch)
        return None
    tx = [j for j in range(code + 100, tail - 100) if I[j] > 100]
    return dict(s=s, wifi=wifi, code=code, tail=tail, end=end, tx=tx)


def report(T, V, I):
    starts = wakes(T, I)
    ws = [p for p in (phases(T, I, s) for s in starts) if p]
    print("log: %d samples, %.0f s, VBUS %.2f V mean; %d wake-ups, %d normal"
          % (len(T), T[-1] - T[0], statistics.mean(V), len(starts), len(ws)))
    rows = []
    for a, b in zip(ws, ws[1:]):
        if b["s"] != starts[starts.index(a["s"]) + 1]:
            continue                 # an odd wake in between
        rows.append(dict(
            boot=(T[a["wifi"]] - T[a["s"]], charge(T, I, a["s"], a["wifi"])),
            wifi=(T[a["code"]] - T[a["wifi"]], charge(T, I, a["wifi"], a["code"])),
            code=(T[a["tail"]] - T[a["code"]], charge(T, I, a["code"], a["tail"])),
            tail=(T[a["end"]] - T[a["tail"]], charge(T, I, a["tail"], a["end"])),
            sleep=(T[b["s"]] - T[a["end"]], charge(T, I, a["end"], b["s"])),
            tx=(len(a["tx"]) * 0.01, sum(I[j] - 58 for j in a["tx"]) * 0.01),
            tx_at=T[a["tx"][0]] - T[a["s"]] if a["tx"] else None,
            period=T[b["s"]] - T[a["s"]]))
    med = lambda f: statistics.median(f(r) for r in rows)
    wake_q = med(lambda r: sum(r[p][1] for p in ("boot", "wifi", "code", "tail")))
    wake_t = med(lambda r: sum(r[p][0] for p in ("boot", "wifi", "code", "tail")))
    print("medians over %d full cycles (period %.2f s):" % (len(rows), med(lambda r: r["period"])))
    print("  phase    time s   mean mA   charge mA*s   share of wake")
    for p in ("boot", "wifi", "code", "tail"):
        t, q = med(lambda r: r[p][0]), med(lambda r: r[p][1])
        print("  %-6s %8.2f %9.1f %12.0f %13.0f %%" % (p, t, q / t, q, 100 * q / wake_q))
    t, q = med(lambda r: r["tx"][0]), med(lambda r: r["tx"][1])
    print("  LoRa TX  %.2f s at +%.0f mA over code.py, %.1f mA*s (%.1f %% of the wake), "
          "%.2f s after the wake starts" % (t, q / t if t else 0, q, 100 * q / wake_q,
                                             med(lambda r: r["tx_at"] or 0)))
    print("  wake   %8.2f %9.1f %12.0f   = %.2f mAh" % (wake_t, wake_q / wake_t, wake_q,
                                                         wake_q / 3600))
    t, q = med(lambda r: r["sleep"][0]), med(lambda r: r["sleep"][1])
    print("  sleep  %8.2f %9.3f %12.1f   (below the meter's 1 mA resolution)" % (t, q / t, q))
    cyc = med(lambda r: sum(r[p][1] for p in ("boot", "wifi", "code", "tail", "sleep"))
              / r["period"])
    print("  cycle average %.2f mA at the USB input" % cyc)
    return ws, starts


# ----------------------------------------------------------------- SVG

SURFACE, INK, INK2, MUTED, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#8a8984", "#e4e3df"
SERIES = "#2a78d6"


def svg_chart(T, I, p, nxt, path):
    W, H = 960, 640
    L, R = 64, 24
    out = []
    add = out.append
    add('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d" '
        'font-family="system-ui, -apple-system, Segoe UI, Roboto, sans-serif">' % (W, H, W, H))
    add('<rect width="%d" height="%d" rx="12" fill="%s"/>' % (W, H, SURFACE))
    add('<text x="%d" y="34" font-size="18" font-weight="600" fill="%s">Board current over '
        'two deep-sleep cycles</text>' % (L, INK))
    add('<text x="%d" y="56" font-size="13" fill="%s">XIAO ESP32-S3 Plus + Wio-E5, '
        'deep_sleep, 300 s period, current drawn at the 5 V USB input (100 samples/s)</text>'
        % (L, INK2))

    def panel(y0, h, t0, t1, ymax, xticks, xfmt, data, title):
        x = lambda t: L + (t - t0) / (t1 - t0) * (W - L - R)
        y = lambda ma: y0 + h - min(ma, ymax) / ymax * h
        add('<text x="%d" y="%d" font-size="14" font-weight="600" fill="%s">%s</text>'
            % (L, y0 - 14, INK, title))
        for v in range(0, ymax + 1, 100):
            add('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke="%s" stroke-width="1"/>'
                % (L, W - R, y(v), y(v), GRID))
            add('<text x="%d" y="%.1f" font-size="12" fill="%s" text-anchor="end">%d</text>'
                % (L - 8, y(v) + 4, INK2, v))
        add('<text x="16" y="%.1f" font-size="12" fill="%s" transform="rotate(-90 16 %.1f)" '
            'text-anchor="middle">mA</text>' % (y0 + h / 2, INK2, y0 + h / 2))
        for t in xticks:
            add('<text x="%.1f" y="%d" font-size="12" fill="%s" text-anchor="middle">%s</text>'
                % (x(t), y0 + h + 18, INK2, xfmt(t)))
        pts = " ".join("%.1f,%.1f" % (x(t), y(i)) for t, i in data)
        add('<polygon points="%.1f,%.1f %s %.1f,%.1f" fill="%s" fill-opacity="0.10"/>'
            % (x(data[0][0]), y(0), pts, x(data[-1][0]), y(0), SERIES))
        add('<polyline points="%s" fill="none" stroke="%s" stroke-width="1.5" '
            'stroke-linejoin="round"/>' % (pts, SERIES))
        add('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke="%s" stroke-width="1"/>'
            % (L, W - R, y(0), y(0), MUTED))
        return x, y

    # Panel 1: both wakes, 0.2 s means.
    s, n = p["s"], nxt["s"]
    base = T[s]
    a, b = base - 10, T[n] + 30
    bins = {}
    for k in range(s - 2000, len(T)):
        if T[k] > b:
            break
        if T[k] >= a:
            bins.setdefault(int((T[k] - base) / 0.2), []).append(I[k])
    data = [(key * 0.2, sum(v) / len(v)) for key, v in sorted(bins.items())]
    x, y = panel(110, 170, a - base, b - base, 300, range(0, 331, 30),
                 lambda t: "%d s" % t, data,
                 "Two wake-ups, 300 s apart (0.2 s averages)")
    period = T[n] - base
    sleep_mid = (T[p["end"]] - base + period) / 2
    add('<text x="%.1f" y="%.1f" font-size="13" fill="%s" text-anchor="middle">deep sleep '
        '≈ 278 s, below 1 mA</text>' % (x(sleep_mid), y(0) - 14, INK2))
    for t, label in ((0, "wake ≈ 22 s"), (period, "wake ≈ 22 s")):
        add('<text x="%.1f" y="%.1f" font-size="13" fill="%s">%s</text>'
            % (x(t) + 14, y(125), INK, label))

    # Panel 2: the first wake at full resolution, with phases.
    a, b = -1.0, 24.0
    data = [(T[k] - base, I[k]) for k in range(s - 200, p["end"] + 300) if a <= T[k] - base <= b]
    y0, h = 380, 200
    x, y = panel(y0, h, a, b, 300, range(0, 25, 2), lambda t: "%d s" % t, data,
                 "One wake-up in detail (every sample)")
    bounds = [("boot", s, p["wifi"]), ("Wi-Fi join (firmware)", p["wifi"], p["code"]),
              ("code.py, Wi-Fi off", p["code"], p["tail"]), ("before sleep", p["tail"], p["end"])]
    for idx, (name, i0, i1) in enumerate(bounds):
        t0, t1 = T[i0] - base, T[i1] - base
        mean = statistics.mean(I[i0:i1])
        if idx % 2 == 0:
            add('<rect x="%.1f" y="%d" width="%.1f" height="%d" fill="%s" fill-opacity="0.05"/>'
                % (x(t0), y0, x(t1) - x(t0), h, INK))
        add('<text x="%.1f" y="%d" font-size="12" fill="%s" text-anchor="middle">%s</text>'
            % ((x(t0) + x(t1)) / 2, y0 + 16, INK, name))
        add('<text x="%.1f" y="%d" font-size="12" fill="%s" text-anchor="middle">'
            '%.1f s · %.0f mA</text>' % ((x(t0) + x(t1)) / 2, y0 + 32, INK2, t1 - t0, mean))
    add('<text x="%.1f" y="%.1f" font-size="12" fill="%s">deep sleep</text>'
        % (x(T[p["end"]] - base) + 8, y(0) - 8, INK2))
    if p["tx"]:
        tt = T[p["tx"][0]] - base
        add('<line x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f" stroke="%s" stroke-width="1"/>'
            % (x(tt), x(tt), y(125), y(200), INK2))
        add('<text x="%.1f" y="%.1f" font-size="12" fill="%s" text-anchor="middle">LoRa TX '
            '≈ 50 ms</text>' % (x(tt), y(205), INK))
    add('<text x="%d" y="%d" font-size="12" fill="%s">time since the wake-up · '
        'phases from the current alone; see README, Power consumption</text>'
        % (L, H - 14, MUTED))
    add('</svg>')
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out) + "\n")
    print("wrote", path)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("db", help="power-meter SQLite export (table pd_chart)")
    ap.add_argument("--svg", help="write a chart of two consecutive wake-ups here")
    ap.add_argument("--wake", type=int, default=1,
                    help="which wake-up starts the chart (0 = first in the log)")
    args = ap.parse_args()
    T, V, I = load(args.db)
    ws, starts = report(T, V, I)
    if args.svg:
        p = ws[args.wake]
        k = starts.index(p["s"])
        nxt = next((w for w in ws if w["s"] == starts[k + 1]), None) if k + 1 < len(starts) else None
        if nxt is None:
            sys.exit("wake %d has no normal wake after it; try another --wake" % args.wake)
        svg_chart(T, I, p, nxt, args.svg)


if __name__ == "__main__":
    main()
