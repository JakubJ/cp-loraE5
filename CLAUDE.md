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
`$PICO_HOST`. They read `CIRCUITPY_WEB_API_PASSWORD` from the **local**
`settings.toml`, else prompt.

Typical loop: edit → `deploy.py` → `watch.py` (the Pico auto-reloads ~3 s after
an upload, so `watch.py` catches the fresh boot banner).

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
`boot.py`, `src/*.py`) — that's deliberate; secrets go over USB once.
**Editing it requires a hard power-cycle**; a soft reload silently keeps the old
values, both in firmware and in the config cache.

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

### The watchdog is intentionally disabled

On CP 10.2.1, `microcontroller.watchdog` with `mode=RESET` fires immediately on
some boot sequences regardless of timeout, producing a reset loop. `LoraE5`
still accepts a `watchdog=` kwarg and has a `_feed()` no-op purely for
compatibility with the older call sites. Do not re-enable it without testing on
hardware. (The `code.py` module docstring still describes the old watchdog
behaviour and is stale relative to `main()`.)

## Duty-cycle budget is a hard constraint

EU868 band + ADR off, 4-byte payload, 5-minute period ≈ 17 s airtime/day
against TTN's 30 s/24 h fair-use cap — **assuming SF7**.
`src/config.py` refuses a period below 30 s. Raising the rate, enabling ADR, or
letting the spreading factor drift up blows the budget (SF12 at 5 min is ~14×
over). Re-check airtime before touching `REGION`, `set_adr`, or the period.

`AT+DR` is overloaded on the LoRa-E5 — `AT+DR=EU868` sets the *band*,
`AT+DR=5` sets the *data rate*. `_init_lora` sends both, in the order
`set_region()` -> `set_adr(False)` -> `set_data_rate(5)`; that order is
required, because selecting a band resets the DR to the band default and ADR
lets the network move it again. It then reads the value back with
`get_data_rate()` and logs a WARNING on mismatch.

**Unverified on hardware:** the `AT+DR=5` write and the read-back were written
from the AT spec and have never run against a real module. `get_data_rate()`
returns `None` rather than raising on an unexpected response, so a format
surprise degrades to a warning instead of blocking the join — but if the first
real boot warns, treat the airtime budget as invalid until it is sorted.

## LoRa-E5 driver notes

- `AT+MSGHEX` (unconfirmed) is what we use; `AT+CMSGHEX` (confirmed) exists in
  `send_hex(confirmed=True)` but costs downlink airtime — actuators only.
- `ATE0` at init silences command echo; `_send_cmd` still tolerates an echoed
  line, and retries 3× before raising `ATError`.
- `join()` and `send_hex()` bypass `_send_cmd` because they wait on unsolicited
  `+JOIN:` / `Done` / `+CMSGERR` events rather than a plain `OK`.
- `set_region()` and `set_data_rate()` both emit `AT+DR`; the argument type is
  what distinguishes them. Never "simplify" them into one call.
- The Cayenne LPP voltage channel (ch 2) is **omitted** when
  `microcontroller.cpu.voltage` is `None`, which is the current RP2350 case —
  payloads are 4 bytes, not 8. Keep both paths working.
