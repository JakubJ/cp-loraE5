# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A CircuitPython 10.x firmware project for a battery-powered LoRaWAN node: a
**Seeed XIAO ESP32-S3 Plus** uplinks chip temperature and battery voltage to
The Things Network v3 via a Seeed Wio-E5 mini (LoRa-E5 mini) on UART
(D0=GPIO1 TX, D1=GPIO2 RX, 9600 8N1), deep-sleeping between uplinks. See
`README.md` for hardware/TTN setup, `docs/pinout.md` for wiring and
`docs/bringup-esp32s3.md` for what is still unverified on the new board.

**Hardware history matters when reading "verified" notes.** Until 2026-11-23
the node ran on a Raspberry Pi Pico 2 W (CircuitPython 10.3.2, no `alarm`
module, ~30 mA with Wi-Fi off). Everything about the LoRa-E5, TTN, joins,
airtime and the gateway was verified there and still holds — same E5, same
TTN device. On the ESP32-S3 (2026-11-24/25, USB power, no battery yet):
init, join, uplinks, the deep-sleep wake path (24 h, same session,
no rejoin), the maintenance downlink, production Wi-Fi keys
(`LORA_WIFI_*`) and the Web Workflow on demand (2026-11-27/28) are
verified, and battery sense on D3 since 2026-11-28 (LiPo fitted, divider
calibrated to 2.032; `GPIO10` floats); battery current is **not yet
measured** — `docs/bringup-esp32s3.md` has the status and measurements. The
Pico is still supported through `src/board_hw.py`.

**There is no build, no linter, and no test suite.** The only way to verify a
change is to deploy it to real hardware and read the REPL output. Do not claim a
change works without doing that (or say plainly that it's unverified).

## Two execution contexts

Never mix them up:

- **`code.py`, `boot.py`, `src/*.py`** run **on the device** under CircuitPython.
  Stdlib is tiny — no `pathlib`, no `typing`, no `dataclasses`. Modules used:
  `microcontroller`, `wifi`, `board`, `busio`, `analogio`, `alarm` (guarded,
  may be missing), `time`. `src/` has
  an `__init__.py` so `from src.lora_e5 import LoraE5` works on-device.
  Builtins differ from CPython too: `bytes.decode()` takes **no keyword
  arguments** and ignores a positional `"replace"` (it still raises
  `UnicodeError`) — use `_to_text()` in `src/lora_e5.py`, never
  `decode(..., errors=...)`. Code that runs fine under CPython can still crash
  on-device. **Floats are single precision** (~7 digits): `time.time()`
  (~9.5e8 after a power-cycle, RTC starts at 2000-01-01) as a float
  resolves only 64 s — on 2026-11-25 that scrambled the deep-sleep slots
  into 211–401 s gaps while the host test passed. Keep clock arithmetic in
  ints (`time.time() * 1000`, `monotonic_ns()`).
- **Host-testable on-device code:** `src/cayennelpp.py` and
  `src/lora_e5.py` (`parse_downlink()`, `_redact()`) import no hardware
  modules — keep it that way. For control-flow changes in `code.py`, a host
  simulation with stub `board`/`microcontroller`/`wifi`/`busio`/`alarm`/
  `analogio` modules, a fake E5 answering on the UART and a patched clock
  catches most logic bugs before a deploy costs a join (that is how the
  power-mode/maintenance flow was checked on 2026-11-23; the script is not in
  the repo).
- **`tools/*.py`** run **on the host** under CPython 3. Deliberately
  **stdlib-only, zero third-party deps** — `tools/repl.py` hand-rolls a
  WebSocket client because `websockets` and `websocket-client` both choke on the
  ANSI/OSC frames CircuitPython emits (see its module docstring).

## Commands

```bash
python3 tools/deploy.py                      # push code.py, boot.py, src/*.py
python3 tools/deploy.py --files code.py      # push one file
PICO_HOST=192.0.2.10 python3 tools/deploy.py   # or --host

python3 tools/watch.py --seconds 60          # tail the REPL (auto-reconnect)
python3 tools/repl.py --reload               # Ctrl-D: restart code.py
python3 tools/repl.py --send 'print(1+1)'    # one-shot REPL command
./scripts/open_serial.sh                     # same REPL, in a browser
python3 tools/uplink_report.py --app <ttn-app-id> --hours 24 --anchor-fcnt 3 --ppm 12760
                                             # uplink timing from TTN Storage
./scripts/bootstrap.sh                       # refetch the CP bundle into lib/
```

All host tools default to host `pico.local` (a leftover from the Pico),
overridable with `--host` or `$PICO_HOST`. In practice `pico.local` does not
resolve: the Pico advertised itself as `cpy-<last 6 MAC hex>`, the XIAO
ESP32-S3 as `cpy-esp32_s3_sense-<12 MAC hex>`, and mDNS often doesn't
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

Typical loop: edit → `deploy.py` → `watch.py` (the board auto-reloads ~3 s after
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

## settings.toml has four consumers

One gitignored file at the CIRCUITPY root, read by three different things
and rewritten by a fourth:

1. **CircuitPython firmware**, before `code.py` runs — `CIRCUITPY_WIFI_*` and
   `CIRCUITPY_WEB_API_PASSWORD`. With `CIRCUITPY_WIFI_SSID` set the firmware
   connects at **every** boot, deep-sleep wakes included, and `code.py` only
   waits for `wifi.radio.connected`. Without it, `code.py` connects itself
   (`_wifi_on()`) with `LORA_WIFI_SSID`/`LORA_WIFI_PASSWORD` for the power-on
   window and maintenance windows — but then **there is no Web Workflow**:
   on 10.3.2 the firmware starts its HTTP server only when
   `CIRCUITPY_WIFI_SSID` is set, and a connection from `code.py` or the REPL
   doesn't start it (port 80 refused, verified 2026-11-25) — hence item 4.
   Also, "Code done running" drops a connection made by user code. The
   firmware tries to start the Web Workflow twice per boot: in `start_mp()`
   *before* `boot.py` runs (`main.c`, `run_boot_py()`) and in
   `supervisor_workflow_start()` after it; only the second sees changes
   `boot.py` makes, and neither stops a connection the first one made.
   `boot.py` does no networking. It calls `storage.disable_usb_drive()`,
   which hands the filesystem to CircuitPython and the Web Workflow (uploads
   get HTTP 409 while a computer has the drive mounted; the trade-off is
   that USB shows no CIRCUITPY drive, so recovery goes through safe mode),
   then `web_switch.boot()` (item 4).
2. **`src/config.py`** on-device — the `LORA_*` keys (plus `CIRCUITPY_WIFI_*`
   for `_wifi_on()`). It parses the file itself rather than `import settings`,
   because some CP builds don't generate that module. Parsed once and cached
   per boot. Board overrides: `LORA_UART_TX`, `LORA_UART_RX`,
   `LORA_BATTERY_PIN` (`""` disables), `LORA_BATTERY_DIVIDER`.
3. **`tools/deploy.py` / `tools/repl.py`** on the host — the web password, via
   regex over the repo-local copy.
4. **`boot.py` → `src/web_switch.py`** rewrites the board's own copy for
   the Web Workflow on demand (README has the flow). A maintenance
   downlink in `deep_sleep` with `LORA_WIFI_*` makes `code.py` store
   `CMD_ENABLE` in `alarm.sleep_memory` (bytes 8–11; the schedule slot is
   0–6) and deep-sleep 1 s; `boot.py` then renames `LORA_WIFI_SSID/PASSWORD`
   → `CIRCUITPY_WIFI_*` in place and adds `LORA_WEB_ON = "1"` (write
   `settings.new`, read back, rename the old file to `settings.bak`, rename
   the new one in, delete the backup; `_heal()` finishes an interrupted
   swap). After the window `code.py` stores `CMD_DISABLE` before every sleep
   while the marker is there, and `boot.py` switches back whenever it sees
   the marker without `CMD_ENABLE`. The wake that switches back still joins
   Wi-Fi once (the pre-`boot.py` Web Workflow start, see item 1): ~920
   mA·s instead of 384. A reload during the window (`_reloaded()`) resumes
   it without a join. Every action goes to `/web_switch.log` (2 kB cap) —
   `boot_out.txt` only holds the latest boot. `websettings.py` is pure and
   host-tested; the host simulation (stub modules, fake E5, temp CIRCUITPY)
   is not in the repo. `config.firmware_wifi()` is True while switched, so
   `LORA_SLEEP_CLOCK_PPM_DEV` applies then.

**`deploy.py` never uploads `settings.toml`** (`DEFAULT_FILES` is `code.py`,
`boot.py`, `src/*.py`) — that's deliberate; secrets go over USB once. Once the
board already has the right web password it can also be PUT to
`/fs/settings.toml`, but only when the user explicitly asks.
**Editing it requires a hard power-cycle**; a soft reload silently keeps the old
values, both in firmware and in the config cache. `microcontroller.reset()` from
the REPL is **not** a reliable substitute: on the Pico 2 W the board once
dropped off the network after it and only came back after the user unplugged
it. Ask the user to power-cycle instead. The board's copy must never get the
`TTN_API_KEY*` entries that the user keeps in the local `settings.toml` for
host-side TTN access: when uploading, fetch the board's file, change only the
needed key, and PUT that back.

`LORA_DEVEUI` is only printed in the boot banner — it is never written to the
module, which always uses its factory DevEUI (`AT+ID=DevEui`). TTN must be
registered with the module's value; keep the setting equal to it so the banner
doesn't lie.

USB recovery: to get CIRCUITPY back while `boot.py` hides it, use the USB
serial REPL (the ESP32-S3 has native USB, so the console stays available):
`microcontroller.on_next_reset(microcontroller.RunMode.SAFE_MODE)` then
`microcontroller.reset()`. A drive with only `INDEX.HTM`/`INFO_UF2.TXT` is a
UF2 bootloader (TinyUF2 on the XIAO after a double-tap of RESET, BOOTSEL on
the Pico), not CIRCUITPY — copying `.py` files there does nothing.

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
deep_sleep wake (TimeAlarm)? → _after_deep_sleep: Wi-Fi off, uplink with the
     existing session (no init, no join), maintenance downlink? → stay awake
     in _run(); else deep sleep for the rest of the period
cold boot:
_bring_up_wifi (always_on: retries forever, never raises)
  → _init_lora: ATE0, AT+DR=EU868, AT+ADR=OFF, LWOTAA, JoinEUI, AppKey, port
     └─ ATError → retry every 5 s (bad wiring / no power shouldn't burn backoff)
  → _run: _join_with_backoff: 30/60/120/300/600 s
     └─ whole cycle fails → microcontroller.reset()
  → _uplink_loop on a fixed schedule every LORA_UPLINK_PERIOD_SECONDS
     ├─ after each uplink: maintenance downlink (FPort 10) opens/closes Wi-Fi
     ├─ window over → Wi-Fi off; deep_sleep mode → deep sleep between uplinks
     └─ any ATError / False / unexpected exception → back to _run to rejoin
```

Layering: `code.py` (policy) → `src/uplink.py` (thin seam) → `src/cayennelpp.py`
(pure encoder, host-testable) and `src/lora_e5.py` (AT driver, owns the
protocol, gets the UART from outside). `src/board_hw.py` is the only place
that knows pins: keyed by `board.board_id` (`seeed_xiao_esp32_s3_sense` —
the CircuitPython build for the plain, Sense and Plus XIAO S3 — or
`raspberry_pi_pico2_w`), with settings.toml overrides. It uses
`microcontroller.pin.GPIO*` names because 10.3.2 has no Plus `board.D11+`
aliases. Keep the encoder free of hardware imports.

`_sleep()` sleeps in 1 s slices so the Web Workflow stays responsive during the
5-minute idle — never replace it with a bare `time.sleep(period)`.

### Power modes (`LORA_POWER_MODE`)

Idle, not the radio, dominates consumption. Measured on the Pico 2 W
(2026-11-23, USB meter): ~60 mA with Wi-Fi, ~30 mA steady with Wi-Fi off — the
reason for the move to the ESP32-S3, whose deep sleep is ~35 µA on paper. An
uplink costs < 0.01 mAh. Levers:

- **E5 sleep, every mode:** `_uplink_once()` calls `lora.sleep()`
  (`AT+LOWPOWER`) after each successful uplink. `LoraE5` tracks `_asleep`
  (starting `True`, because after a deep-sleep wake the E5 is still
  asleep) and every command first calls `wake()`: a throwaway `AT`, then a
  drain of `+LOWPOWER: WAKEUP`/`+AT: OK`. If the firmware rejects
  `AT+LOWPOWER`, `sleep()` gives up for that boot instead of breaking uplinks.
- **`wifi_window`:** Wi-Fi up for `WIFI_SERVICE_WINDOW_S` (600 s) after a cold
  boot, then `wifi.radio.enabled = False` — Web Workflow is gone until a
  maintenance downlink or the next power-cycle (which costs a join).
  Power-saving modes wait at most `WIFI_WAIT_S` for Wi-Fi instead of forever.
- **Maintenance window:** a downlink on FPort `MAINT_PORT` (10) — first byte =
  minutes (empty = 10, `00` = close, max 60) — reopens Wi-Fi via `_wifi_on()`
  and keeps the board awake on schedule until it ends. `send_hex()` stores
  the downlink, `take_downlink()` hands it out once. Class A: it arrives in
  the RX windows of the next uplink. The line format
  (`+MSGHEX: PORT: 10; RX: "0A"`) is from the Seeed AT spec; on 4.0.11 the
  parser accepts what the E5 sends (window opened, 2026-11-25 — the raw line
  was not captured). `parse_downlink()` returns None for anything else, so a
  format surprise loses the downlink, never the uplink. In `always_on` it is
  logged and ignored. The window end is checked only after an uplink, so it
  lasts until the first uplink after the requested minutes.
- **`deep_sleep`:** same window, then `alarm.exit_and_deep_sleep_until_alarms`
  between uplinks. Each wake re-runs `code.py`; `_woke_from_deep_sleep()`
  (a `TimeAlarm` in `alarm.wake_alarm`) routes it to `_after_deep_sleep()`,
  which **skips init and join** — the E5 stays powered and keeps the session.
  Never make the wake path join: a join per wake (SF12) would burn the daily
  airtime in about an hour. A failed uplink there falls back to init + join.
  The ESP32-S3 build has `alarm`. **Verified on hardware 2026-11-24:** wakes
  keep the same DevAddr with continuous FCnt and no join (on USB power).
  With `CIRCUITPY_WIFI_SSID` set, the firmware associates on every wake
  before `code.py` switches Wi-Fi off. Measured 2026-11-27 (USB meter,
  `tools/power_report.py`, README Power consumption): a wake is 22 s at
  67 mA mean (0.41 mAh) — boot 1.9 s, firmware Wi-Fi 4.4 s, `code.py`
  12.3 s at 58 mA (the LoRa TX is 50 ms of it), a ~90 mA step of 3.7 s
  before sleep — 4.9 mA average. With `LORA_WIFI_*`, the 20 ms UART
  timeout and RX1 delay 2 s (2026-11-28): **7.4 s, 384 mA·s, 1.3 mA
  average** — boot 1.9 s at 35 mA, TX 3.0 s into the wake, then ~4 s at
  58 mA waiting for RX1/RX2; the "unexplained" seconds of earlier
  measurements were the 1 s UART timeout and TTN's 5 s RX1 delay. **Schedule:** a fixed sleep drifted +5.7 s per cycle (the boot
  before `code.py` isn't measurable from `code.py`), so `src/schedule.py`
  keeps an absolute grid of RTC slots in `alarm.sleep_memory` (the RTC
  survives deep sleep, verified 2026-11-25). The RTC and the wake alarm run
  from the RC oscillator during sleep, ~1.3 % fast on this board (300 s →
  296.2 s, 2026-11-25); `LORA_SLEEP_CLOCK_PPM` stretches the grid to match.
  The right value depends on the Wi-Fi setup (12910 with `CIRCUITPY_WIFI_*`,
  ~8360 with `LORA_WIFI_*`, 2026-11-27), so `config.sleep_clock_ppm()` reads
  `LORA_SLEEP_CLOCK_PPM_DEV` when `CIRCUITPY_WIFI_SSID` is set, else
  `LORA_SLEEP_CLOCK_PPM_PROD`, falling back to the plain key.
  The board can't see that error itself — measure it from TTN uplink times.
  **Verified over 24 h (2026-11-25/26)** with `LORA_SLEEP_CLOCK_PPM =
  "12760"`: 299.96 s mean over 284 gaps (σ 0.74 s, 297.3–302.2 s), phase
  −12.4 s per day, no join; the full-day residual says 12906 ppm (an hour's
  sample said ~13260 — measure over many hours). Measure with
  `tools/uplink_report.py`. The first wake after a
  window is ~+9 s (that sleep is timed from the window, not the grid). On USB power the sleep floor reads
  ~0 mA on a plain USB meter; the 42 mA seen earlier was the POWER-Z
  KM003C's own draw, which it takes from the measured line. The µA figure
  on the battery is still open. Calling `alarm.exit_and_deep_sleep_until_alarms()` from the
  Web Workflow REPL does not really sleep (97 mA, needed a power-cycle) —
  test sleep from `code.py` with no REPL attached.
  CircuitPython simulates deep sleep while USB is connected to a host or a
  Web Workflow REPL is attached — `watch.py` running keeps it awake, so check
  real sleep through TTN with USB unplugged.
  **CircuitPython 10.3.2 for the Pico 2 W has no `alarm` module**:
  `board_hw.has_alarm()` is False there, `_deep_sleep()` returns, and the
  loop falls through to `_sleep()` — i.e. `wifi_window` plus a boot
  warning. Never import `alarm` unguarded: on 2026-11-23 the bare import
  raised `ImportError` when the window closed, `code.py` ended, and the node
  stopped uplinking (with Wi-Fi off, so nobody saw the traceback —
  `supervisor.get_previous_traceback()` showed it after the firmware brought
  Wi-Fi back).

**Verified on hardware (Pico 2 W):** `AT+LOWPOWER` on 4.0.11 answers
`+LOWPOWER: SLEEP`, and the next uplink after the throwaway-`AT` wake goes
through without a rejoin (2026-11-22). With Wi-Fi off after the window,
uplinks continue every 300.0 s in the same session (2026-11-23, power bank).
Once Wi-Fi is off, watch the node through TTN (Console Live data, MQTT or the
Storage Integration), not the REPL.

Wiring rationale that code depends on (details in `docs/pinout.md`): the E5
is on D0/D1, not D6/D7, because the ESP32-S3 ROM prints its boot log on
GPIO43 at every reset incl. each wake; a 100 kΩ pull-up keeps the E5's RX
idle-high while GPIO1 floats in deep sleep (so `preserve_dios` is not used —
it was reported to crash an ESP32-S3 in CircuitPython issue #9691); the E5 is
fed on its 3.3 V rail from the XIAO's 3V3, which stays on in deep sleep, so
the E5 keeps its session.

### The watchdog is intentionally disabled

On CP 10.2.1 (Pico 2 W), `microcontroller.watchdog` with `mode=RESET` fired
immediately on some boot sequences regardless of timeout, producing a reset
loop. Not re-tested on the ESP32-S3. `LoraE5`
still accepts a `watchdog=` kwarg and has a `_feed()` no-op purely for
compatibility with the older call sites. Do not re-enable it without testing on
hardware.

## Duty-cycle budget is a hard constraint

EU868 band + ADR off, 5-minute period: TTN reports `consumed_airtime`
51.5 ms per 4-byte uplink at SF7. With the battery channel the payload is 8
bytes, ~62 ms (calculated, +10 symbols), so 288 uplinks ≈ 18 s/day against
TTN's 30 s/24 h fair-use cap — **assuming SF7**.
`src/config.py` refuses a period below 30 s. Raising the rate, enabling ADR, or
letting the spreading factor drift up blows the budget (SF12 at 5 min is ~14×
over). Re-check airtime before touching `REGION`, `set_adr`, or the period.

**Joins are not covered by that figure and are expensive.** `AT+DR=5` only
applies to data uplinks; the E5 picks the join data rate itself and was seen
sending join-requests at **SF12 (1.48 s airtime) and SF11 (0.82 s)**. One join
costs as much as ~24–29 uplinks, so the ~12 s of headroom is about 8 joins
per 24 h. Every reboot, deploy, `repl.py --reload` and every break out of the uplink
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
- **UART timeout:** `board_hw.new_uart()` passes `timeout=UART_TIMEOUT_S`
  (20 ms). `busio.UART` defaults to 1 s and every `read()` with nothing
  waiting blocks for all of it — the driver's own deadlines never fired in
  time, each AT command took ~2 s and `wake()` 2.06 s (measured
  2026-11-27; now `AT` 0.26 s, wake ~0.35 s). `_drain(t)` therefore reads
  for the whole `t` instead of stopping at the first empty read, or the
  E5's late `+LOWPOWER: WAKEUP` would leak into the next command.
- **RX1 delay is the network's:** the join-accept sets it (TTN default
  5 s), so `+MSGHEX: Done` comes RX1 delay + ~1.5 s after the TX and the
  ESP32 waits for it at 58 mA. The device is set to 2 s in TTN (MAC
  settings → desired RX1 delay); the session picks a change up at the next
  join. `AT+DELAY` shows the E5's default (`RX1,1000`), not the session's
  value — check `mac_state.current_parameters.rx1_delay` through the NS
  API instead. Never change it on the E5 alone: the network would still
  send in the old window.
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
- **Only the original Cayenne LPP types** (Analog Input `0x02`, Temperature
  `0x67`, …). TTN's formatter rejects the whole payload on an unknown type:
  the extended-LPP "Voltage" `0x74` made every uplink decode to
  `decoded_payload: null` on 2026-11-24, temperature included.
- Channel 2 is the **battery voltage** (Analog Input, 0.01 V) from `board_hw.battery_voltage()`
  (ADC through the external 1:2 divider; values outside 2.5–4.6 V become
  `None`). Either channel is **omitted** when its reading is `None` (no
  battery sense on the Pico; a build without `cpu.temperature`) — 4 bytes per
  channel. Keep all paths working; `encode_readings(None, None)` raises.
- The encoder is pure Python and runs under CPython:
  `python -c "import sys; sys.path.insert(0, 'src'); from cayennelpp import encode_readings as e; print(e(38.8))"`
  — check byte order there before deploying.
