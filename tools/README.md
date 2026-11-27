# tools/

## deploy.py

Pushes `.py` files to the board over the Adafruit Web Workflow HTTP API.

```bash
# Default: uploads code.py, boot.py, and all src/*.py
python3 tools/deploy.py

# Custom host / password
python3 tools/deploy.py --host pico.local --password hunter2

# Upload specific files only
python3 tools/deploy.py --files code.py src/uplink.py
```

The deploy script:
1. Reads `CIRCUITPY_WEB_API_PASSWORD` from the local `settings.toml`,
   or prompts if not set.
2. Waits for the workflow to answer, then creates any missing parent
   directories.
3. **PUT**s each file to `http://<host>/fs/<path>` with HTTP Basic Auth.
   The Web Workflow accepts GET, OPTIONS, PUT, DELETE and MOVE — not POST.
   Auth is `Basic base64(":" + password)`, with an empty username.
4. The board auto-reloads `code.py` after ~3 s — and every reload is a new
   LoRaWAN join, which the airtime budget counts.

`settings.toml` is never uploaded — secrets go over USB once.

While the board's `CIRCUITPY` drive is mounted on a computer, uploads fail
with HTTP 409 (`boot.py` normally disables the drive).

## watch.py

Tails the CircuitPython REPL over the Web Workflow WebSocket, reconnecting
whenever CircuitPython closes the socket (it does so ~0.4 s after the last
byte, which is normal).

```bash
python3 tools/watch.py --seconds 60      # 0 = run until interrupted
python3 tools/watch.py --host 10.0.0.5 --quiet
```

## repl.py

One-shot REPL interactions over the same WebSocket.

```bash
python3 tools/repl.py --reload            # Ctrl-D: restart code.py
python3 tools/repl.py --send 'print(1+1)'
```

Both use a hand-rolled WebSocket client: `websockets` (v13+) rejects frames
containing non-UTF-8 bytes, and `websocket-client` chokes on CircuitPython's
fragmented window-title frames.

## uplink_report.py

Uplink timing from the TTN Storage Integration, without touching the board.
In deep sleep TTN's receive times are the only clock that can be trusted.

```bash
python3 tools/uplink_report.py --app <ttn-app-id> --hours 24 --anchor-fcnt 3 --ppm 12760
python3 tools/uplink_report.py --app <ttn-app-id> --after 2026-11-25T12:30:00Z --device <dev-id>
```

It prints:
- the sessions, where a new DevAddr means a join, with any lost fcnt;
- the mean, spread and histogram of the gaps;
- the phase against an ideal `--period` grid, every hour;
- the mean gap and chip temperature per local hour;
- the `LORA_SLEEP_CLOCK_PPM` that would centre the grid, computed from the
  value the board runs with now (`--ppm`);
- the uplink airtime in the last 24 h.

`--anchor-fcnt` is the first uplink on the deep-sleep grid: 3 after a
power-on in `deep_sleep` (fcnt 0–2 fall in the Wi-Fi window).

It needs `TTN_API_KEY`, a key with read rights on the application's Storage
Integration, in the **local** `settings.toml` or the environment. That key
is host-only and must never go into the board's copy. `--app` and `--device`
can come from `TTN_APP_ID` / `TTN_DEVICE_ID` in the same file. The key is
never printed. Storage keeps a limited history, so run the tool within a day
or so.

## power_report.py

Wake-up phases and charge from a USB power-meter log: the SQLite export
with a `pd_chart` table (Time s, VBUS V, IBUS A), as the POWER-Z PC
software writes it. It finds the wake-ups from the current alone, prints
the median time, current and charge per phase (boot, firmware Wi-Fi,
`code.py`, the step before sleep, the LoRa TX), the sleep floor and the
cycle average, and draws two consecutive wake-ups as an SVG.

```bash
python3 tools/power_report.py docs/pd.sqlite --svg docs/power-cycle.svg
python3 tools/power_report.py log.sqlite --svg out.svg --wake 5   # start at another wake
```

The phase thresholds (80 / 40 / 90 mA) fit `deep_sleep` with
`CIRCUITPY_WIFI_*` set on the XIAO ESP32-S3 Plus at 5 V; another setup
may need them changed.

## Common to deploy.py, watch.py and repl.py

All three tools default to `pico.local` (a leftover from the first board,
the Pico 2 W), overridable with `--host` or `$PICO_HOST`. Pass the board's
IP; `GET /cp/version.json` (no auth) shows which board answers.

No external dependencies — host-side stdlib only.
