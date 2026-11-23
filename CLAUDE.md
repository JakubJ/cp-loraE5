# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A CircuitPython 10.x firmware project for a Raspberry Pi Pico 2W that uplinks CPU
die temperature to The Things Network v3 via a Seeed LoRa-E5 mini on UART0
(GP0=TX, GP1=RX, 9600 8N1). See `README.md` for hardware/TTN setup and
`docs/pinout.md` for wiring.

**There is no build, no linter, and no test suite.** The only way to verify a
change is to deploy it to real hardware and read the REPL output. Do not claim a
change works without doing that (or say plainly that it's unverified).

## Two execution contexts

Never mix them up:

- **`code.py`, `boot.py`, `src/*.py`** run **on the device** under CircuitPython.
  Stdlib is tiny — no `pathlib`, no `typing`, no `dataclasses`. Only
  `microcontroller`, `wifi`, `board`, `busio`, `time` are used today. `src/` has
  an `__init__.py` so `from src.lora_e5 import LoraE5` works on-device.
  Builtins differ from CPython too: `bytes.decode()` takes **no keyword
  arguments** and ignores a positional `"replace"` (it still raises
  `UnicodeError`) — use `_to_text()` in `src/lora_e5.py`, never
  `decode(..., errors=...)`. Code that runs fine under CPython can still crash
  on-device.
- **`tools/*.py`** run **on the host** under CPython 3. Deliberately
  **stdlib-only, zero third-party deps** — `tools/repl.py` hand-rolls a
  WebSocket client because `websockets` and `websocket-client` both choke on the
  ANSI/OSC frames CircuitPython emits (see its module docstring).

## Commands

```bash
python3 tools/deploy.py                      # push code.py, boot.py, src/*.py
python3 tools/deploy.py --files code.py      # push one file
PICO_HOST=172.26.25.121 python3 tools/deploy.py   # or --host

python3 tools/watch.py --seconds 60          # tail the REPL (auto-reconnect)
python3 tools/repl.py --reload               # Ctrl-D: restart code.py
python3 tools/repl.py --send 'print(1+1)'    # one-shot REPL command
./scripts/open_serial.sh                     # same REPL, in a browser
./scripts/bootstrap.sh                       # refetch the CP bundle into lib/
```

All host tools default to host `pico.local`, overridable with `--host` or
`$PICO_HOST`. In practice `pico.local` does not resolve: the board advertises
itself as `cpy-<last 6 MAC hex>` (e.g. `cpy-b0ee9a`) and mDNS often doesn't
cross the network anyway, so pass the IP. `GET /cp/version.json` needs no auth
and confirms which board is at an address. The tools read
`CIRCUITPY_WEB_API_PASSWORD` from the **local** `settings.toml`, else prompt;
a 401 means the board's copy has a different password.

`deploy.py` always uploads `code.py` last: each PUT can trigger an
auto-reload, and a new `code.py` running against old `src/` modules crashes to
`>>>`, where later uploads no longer reload it (seen on 2026-11-22 after a
connection reset mid-deploy). A failed upload exits naming the file — re-run
the deploy, the file on the board may be truncated.

The E5 echoes the full AppKey in `+KEY: APPKEY ...`; the driver's debug output
passes every reply through `_redact()`. Keep it that way for any new print of
module replies — the REPL is readable by anyone with the web password.

Typical loop: edit → `deploy.py` → `watch.py` (the Pico auto-reloads ~3 s after
an upload, so `watch.py` catches the fresh boot banner). Auto-reload only
happens while `code.py` is running or finished — if the board is sitting at the
`>>>` prompt (the REPL title says `REPL` instead of `code.py`, e.g. after a
crash), run `repl.py --reload` after deploying. After a crash,
`repl.py --send 'import supervisor;print(supervisor.get_previous_traceback())'`
shows the traceback that `watch.py` missed.

`repl.py --send` types into the REPL; while `code.py` runs, send `$'\x03'`
(Ctrl-C) first. Multi-line input gets mangled by REPL auto-indent — wrap it in
`exec("...")`, and avoid `\r\n` escapes inside it (use `bytes((13, 10))`).
Output stops ~0.4 s after the device goes quiet, so long `time.sleep()` calls
in a `--send` lose their output; print progress while waiting.

## settings.toml has three consumers

One gitignored file at the CIRCUITPY root, read by three different things:

1. **CircuitPython firmware**, before `code.py` runs — `CIRCUITPY_WIFI_*` and
   `CIRCUITPY_WEB_API_PASSWORD`. This is why `code.py` never calls
   `wifi.radio.connect()` — it only waits for `wifi.radio.connected`, and
   `boot.py` does no networking at all (it only calls
   `storage.disable_usb_drive()`, which hands the filesystem to CircuitPython
   and the Web Workflow; the trade-off is that USB shows no CIRCUITPY drive,
   so physical recovery needs safe mode).
2. **`src/config.py`** on-device — the `LORA_*` keys. It parses the file itself
   rather than `import settings`, because some CP builds don't generate that
   module. Parsed once and cached per boot.
3. **`tools/deploy.py` / `tools/repl.py`** on the host — the web password, via
   regex over the repo-local copy.

**`deploy.py` never uploads `settings.toml`** (`DEFAULT_FILES` is `code.py`,
`boot.py`, `src/*.py`) — that's deliberate; secrets go over USB once. Once the
board already has the right web password it can also be PUT to
`/fs/settings.toml`, but only when the user explicitly asks.
**Editing it requires a hard power-cycle**; a soft reload silently keeps the old
values, both in firmware and in the config cache. `microcontroller.reset()` from
the REPL is **not** a reliable substitute: on the Pico 2 W the board once
dropped off the network after it and only came back after the user unplugged
it. Ask the user to power-cycle instead.

`LORA_DEVEUI` is only printed in the boot banner — it is never written to the
module, which always uses its factory DevEUI (`AT+ID=DevEui`). TTN must be
registered with the module's value; keep the setting equal to it so the banner
doesn't lie.

USB recovery: a drive with only `INDEX.HTM` and `INFO_UF2.TXT` is the RP2350
**BOOTSEL** bootloader, not CIRCUITPY (BOOTSEL was held at plug-in) — copying
files there does nothing. To get CIRCUITPY back while `boot.py` hides it, use
the USB serial REPL: `microcontroller.on_next_reset(microcontroller.RunMode.SAFE_MODE)`
then `microcontroller.reset()`.

## Web Workflow auth quirk

The firmware base64-encodes `":" + password` at boot and compares the
`Authorization` header verbatim against that string. So the header must be
`Basic base64(":" + password)` with an **empty username** — see `AUTH_PREFIX` in
`tools/deploy.py` and `tools/repl.py`. Writes use **PUT**, not POST (the
workflow allows GET/OPTIONS/PUT/DELETE/MOVE only); a trailing `/` on the path
means "create directory".

The REPL WebSocket closes ~0.4 s after the last activity — that's normal, not an
error. `repl.py` reopens per command; `watch.py` reconnects in a loop.

## Device control flow and failure ladder

`code.py:main()` is the whole state machine:

```
wait for Wi-Fi (retries forever, never raises)
  → _init_lora: ATE0, AT+DR=EU868, AT+ADR=OFF, LWOTAA, JoinEUI, AppKey, port
     └─ ATError → retry every 5 s (bad wiring / no power shouldn't burn backoff)
  → _join_with_backoff: 30/60/120/300/600 s
     └─ whole cycle fails → microcontroller.reset()
  → uplink loop every LORA_UPLINK_PERIOD_SECONDS
     └─ any ATError / False / unexpected exception → break out to rejoin
```

Layering: `code.py` (policy) → `src/uplink.py` (thin seam) → `src/cayennelpp.py`
(pure encoder, host-testable) and `src/lora_e5.py` (AT driver, owns the UART).
Keep the encoder free of hardware imports.

`_sleep()` sleeps in 1 s slices so the Web Workflow stays responsive during the
5-minute idle — never replace it with a bare `time.sleep(period)`.

### Power modes (`LORA_POWER_MODE`)

Idle, not the radio, dominates consumption: ~55 mA continuously (Wi-Fi ~30,
RP2350 ~20, E5 ~6), while an uplink costs < 0.01 mAh. Three levers:

- **E5 sleep, every mode:** `_uplink_once()` calls `lora.sleep()`
  (`AT+LOWPOWER`) after each successful uplink. `LoraE5` tracks `_asleep`
  (starting `True`, because after a Pico deep-sleep wake the E5 is still
  asleep) and every command first calls `wake()`: a throwaway `AT`, then a
  drain of `+LOWPOWER: WAKEUP`/`+AT: OK`. If the firmware rejects
  `AT+LOWPOWER`, `sleep()` gives up for that boot instead of breaking uplinks.
- **`wifi_window`:** Wi-Fi up for `WIFI_SERVICE_WINDOW_S` (600 s) after a cold
  boot, then `wifi.radio.enabled = False` — Web Workflow is gone until the
  next power-cycle (which costs a join). Power-saving modes wait at most
  `WIFI_WAIT_S` for Wi-Fi instead of forever.
- **`deep_sleep`:** same window, then `alarm.exit_and_deep_sleep_until_alarms`
  between uplinks. Each wake re-runs `code.py`; `_woke_from_deep_sleep()`
  (a `TimeAlarm` in `alarm.wake_alarm`) routes it to `_after_deep_sleep()`,
  which **skips init and join** — the E5 stays powered and keeps the session.
  Never make the wake path join: a join per wake (SF12) would burn the daily
  airtime in about an hour. A failed uplink there falls back to init + join.
  **CircuitPython 10.3.2 for the Pico 2 W has no `alarm` module**, so this
  path has never run: `_have_alarm()` is False, `_deep_sleep()` returns, and
  the loop falls through to `_sleep()` — i.e. `wifi_window` plus a boot
  warning. Never import `alarm` unguarded: on 2026-11-23 the bare import
  raised `ImportError` when the window closed, `code.py` ended, and the node
  stopped uplinking (with Wi-Fi off, so nobody saw the traceback —
  `supervisor.get_previous_traceback()` showed it after the firmware brought
  Wi-Fi back).

**Verified on hardware:** `AT+LOWPOWER` on 4.0.11 answers `+LOWPOWER: SLEEP`,
and the next uplink after the throwaway-`AT` wake goes through without a
rejoin (2026-11-22). With Wi-Fi off after the window, uplinks continue every
300.0 s in the same session (2026-11-23, power bank). Once Wi-Fi is off,
watch the node through TTN (Console Live data, MQTT or the Storage
Integration), not the REPL. Not measured yet: the actual current on `VSYS`.

### The watchdog is intentionally disabled

On CP 10.2.1, `microcontroller.watchdog` with `mode=RESET` fires immediately on
some boot sequences regardless of timeout, producing a reset loop. `LoraE5`
still accepts a `watchdog=` kwarg and has a `_feed()` no-op purely for
compatibility with the older call sites. Do not re-enable it without testing on
hardware.

## Duty-cycle budget is a hard constraint

EU868 band + ADR off, 4-byte payload, 5-minute period: TTN reports
`consumed_airtime` 51.5 ms per uplink at SF7, so 288 uplinks ≈ 15 s/day against
TTN's 30 s/24 h fair-use cap — **assuming SF7**.
`src/config.py` refuses a period below 30 s. Raising the rate, enabling ADR, or
letting the spreading factor drift up blows the budget (SF12 at 5 min is ~14×
over). Re-check airtime before touching `REGION`, `set_adr`, or the period.

**Joins are not covered by that figure and are expensive.** `AT+DR=5` only
applies to data uplinks; the E5 picks the join data rate itself and was seen
sending join-requests at **SF12 (1.48 s airtime) and SF11 (0.82 s)**. One join
costs as much as ~29 uplinks, so the ~15 s of headroom is about 10 joins per
24 h. Every reboot, deploy, `repl.py --reload` and every break out of the uplink
loop to rejoin costs one join, or more if attempts fail. On 2026-11-22 a
debugging session spent ~22 s on 16 joins in a single afternoon. Don't restart
the device in a loop to reproduce something. Batch deploys, and budget joins
explicitly when testing on hardware.

`AT+DR` is overloaded on the LoRa-E5 — `AT+DR=EU868` sets the *band*,
`AT+DR=5` sets the *data rate*. `_init_lora` sends both, in the order
`set_region()` -> `set_adr(False)` -> `set_data_rate(5)`; that order is
required, because selecting a band resets the DR to the band default and ADR
lets the network move it again. It then reads the value back with
`get_data_rate()` and logs a WARNING on mismatch.

**Verified on hardware** (E5 firmware 4.0.11, 2026-11-22): `AT+DR` answers
`+DR: DR5` then `+DR: EU868 DR5  SF7  BW125K`, and boot logs
`[init] data rate confirmed: DR5`. `get_data_rate()` still returns `None`
rather than raising on an unexpected response, so a different firmware degrades
to a warning instead of blocking the join — if a boot ever warns, treat the
airtime budget as invalid until it is sorted.

## LoRa-E5 driver notes

- `AT+MSGHEX` (unconfirmed) is what we use; `AT+CMSGHEX` (confirmed) exists in
  `send_hex(confirmed=True)` but costs downlink airtime — actuators only.
- **Reply format (firmware 4.0.11, seen on hardware):** there is no bare `OK`.
  Every reply is `+<NAME>: ...` where `<NAME>` is the command without `AT+`
  (`AT` → `+AT: OK`, `AT+DR=EU868` → `+DR: EU868`, `AT+MODE=LWOTAA` →
  `+MODE: LWOTAA`), and failures are `+<NAME>: ERROR(<n>)`, not `+ERR`.
  `_send_cmd` derives the expected prefix via `_reply_prefix()`, detects errors
  via `_is_error()`, and keeps reading ~0.2 s after a match because some
  commands (e.g. `AT+DR`) reply with several lines. The Seeed AT spec PDF
  describes an older format — trust the module over the PDF.
- `ATE0` is **not supported** on 4.0.11 (`+AT: ERROR(-11)`, so every boot logs
  two retries); `init()` swallows that and the module doesn't echo anyway.
  `_send_cmd` still tolerates an echoed line, and retries 3× before raising
  `ATError`.
- `join()` and `send_hex()` bypass `_send_cmd` because they wait on
  multi-line event streams. A join prints `+JOIN: Start`, `NORMAL`, then
  `Network joined` + `NetID ... DevAddr ...` or `Join failed`, and always ends
  with `+JOIN: Done`. An uplink prints `+MSGHEX: Start`, optional
  `FPENDING`/`RXWIN1, RSSI ..., SNR ...`, then `+MSGHEX: Done`. Both must read
  through to their own `Done`: `join()` once returned at `Network joined`, and
  the leftover `+JOIN: Done` made `send_hex()` report success before the
  uplink finished. `send_hex()` also drains the UART first and ignores lines
  without its own `+MSGHEX:`/`+CMSGHEX:` prefix.
- **Occasional `+JOIN: Join failed` is a gateway fault, not ours.** Diagnosed
  on 2026-11-22 from TTN Live data: the network accepted every join-request
  (`js.join.accept`), but on the failures the nearby gateway
  `eui-3133303720005200` refused to transmit the join-accept
  (`ns.down.transmission.fail`, result `TOO_EARLY`). All three `TOO_EARLY`s hit
  while that gateway's 32-bit µs concentrator `timestamp` was within the last
  ~128 s (2^27 µs) before it wraps at 2^32 (every ~71.6 min); all 12 joins
  through it outside that window succeeded. That points to wrap handling in the
  gateway's packet forwarder. One more failure (DevNonce 9F73) had no `tx.fail`
  event and is unexplained. The window is ~3 % of the time, so it's rare in
  normal use; the existing 30/60/120 s backoff gets past it by the third
  attempt at the latest. The real fix is on the gateway (forwarder/firmware
  update or Basic Station, plus NTP — its clock was also ~56 s off). Earlier
  "the first join always fails" was a small-sample artefact (3 of 14).
- To diagnose join problems, use TTN Console → device → Live data, not the
  device: the REPL only ever shows `Join failed`. Look for `js.join.accept`
  (network said yes), `ns.down.transmission.fail` + `result` (gateway refused),
  `ns.up.join.cluster.fail` `mic_mismatch` (wrong AppKey). Compare each
  gateway's `rx_metadata.timestamp` with 2^32 = 4 294 967 296.
- `set_region()` and `set_data_rate()` both emit `AT+DR`; the argument type is
  what distinguishes them. Never "simplify" them into one call.

## Cayenne LPP payload

- Multi-byte values are **big-endian** (MSB first). TTN's built-in
  `CayenneLPP` uplink formatter (Console → Application → Payload formatters)
  decodes them; LSB-first turned 36.5 °C into 2790.5 °C. Reference vector:
  38.8 °C → `01 67 01 84` → `{"temperature_1": 38.8}`.
- The voltage channel (ch 2) is **omitted** when
  `microcontroller.cpu.voltage` is `None`, which is the current RP2350 case —
  payloads are 4 bytes, not 8. Keep both paths working.
- The encoder is pure Python and runs under CPython:
  `python -c "import sys; sys.path.insert(0, 'src'); from cayennelpp import encode_readings as e; print(e(38.8))"`
  — check byte order there before deploying.
