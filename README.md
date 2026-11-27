# cp-loraE5 — XIAO ESP32-S3 + LoRa-E5 mini → The Things Network

Battery-powered LoRaWAN sensor node. A **Seeed XIAO ESP32-S3 Plus**
(CircuitPython 10.x) wakes every five minutes, reads its chip temperature and
battery voltage, and uplinks them over a **Seeed Wio-E5 mini** (LoRa-E5 mini)
on UART to **The Things Network v3** (Cayenne LPP payload). Between uplinks
both chips deep-sleep.

Development and maintenance are **Wi-Fi only**: push code with the Adafruit
Web Workflow and watch the REPL over its WebSocket. To save power, Wi-Fi is
only on for a 10-minute window after power-on, or when a **TTN downlink opens
a maintenance window** — see [Power](#power-consumption) and
[Maintenance window](#maintenance-window-via-downlink).

> **Status (2026-11-26): running on the ESP32-S3, bring-up in progress.**
> Init, join, uplinks, the deep-sleep wake path (24 h, one session, no join,
> 299.96 s mean — see [Uplink timing](#uplink-timing-in-deep-sleep))
> and the maintenance downlink work on the board (USB power); battery sense
> and battery current are still to be verified — see [`docs/bringup-esp32s3.md`](docs/bringup-esp32s3.md). Everything marked
> *verified* below was verified on the Pico 2 W with the same LoRa-E5, TTN
> application and gateway. The Pico 2 W is still supported
> ([Legacy](#legacy-raspberry-pi-pico-2-w)).

## Hardware

- Seeed **XIAO ESP32-S3 Plus** (ESP32-S3, 16 MB flash, 8 MB PSRAM, Wi-Fi
  antenna attached). The plain XIAO ESP32-S3 works too — same CircuitPython
  build, same pins.
- Seeed **Wio-E5 mini** (LoRa-E5 mini; LoRaWAN 1.0.3, EU868, AT firmware 4.0.11)
- 1-cell LiPo with protection circuit (charged by the XIAO over USB-C)
- 100 kΩ (UART pull-up), 2 × 1 MΩ (battery divider), 100 µF + 2 × 100 nF
- 4 jumper wires

### Wiring

| XIAO ESP32-S3 Plus | → | Wio-E5 mini / part |
|---|---|---|
| `3V3` | → | `3V3` (module rail — **not** `5V`/`VIN`) |
| `GND` | → | `GND` |
| `D0` = GPIO1 (UART TX) | → | `RX`, plus 100 kΩ pull-up to 3V3 |
| `D1` = GPIO2 (UART RX) | ← | `TX` |
| `D3` = GPIO4 (ADC) | ← | midpoint of 1 MΩ / 1 MΩ from `BAT+` to `GND` |
| `BAT+` / `BAT−` pads | ← | LiPo |

Schematic, the reasons for each pin (why not the silkscreen TX/RX on D6/D7,
why the pull-up, why an external divider) and how to find the E5's 3.3 V pin
with a meter: [`docs/pinout.md`](docs/pinout.md).

> **Measure before you wire.** The Wio-E5 mini breaks out its regulator input
> (~5 V) and its 3.3 V module rail; the XIAO's 3V3 goes to the latter. Never
> plug the E5's own USB-C while it is wired to the XIAO.

## First-time setup

### 1. Flash CircuitPython

1. Hold **BOOT**, plug the XIAO into USB-C, release BOOT (ROM download mode).
2. Open <https://circuitpython.org/board/seeed_xiao_esp32s3/> in Chrome or
   Edge, click **Open Installer** and choose the full install (TinyUF2
   bootloader + CircuitPython). The build is `seeed_xiao_esp32_s3_sense`; the
   same firmware serves the plain, Sense and Plus boards. Tested target:
   **10.3.2**.
3. The board reappears as the `CIRCUITPY` USB drive.

### 2. Copy settings and code over USB

```bash
cp settings.toml.example settings.toml
$EDITOR settings.toml          # Wi-Fi, web password, LoRaWAN keys, power mode
```

Copy onto `CIRCUITPY`, **in this order**: `settings.toml`, `src/`,
`code.py`, and `boot.py` **last**. Then unplug and power the board up again
(hard reset).

> **Why the order.** `boot.py` calls `storage.disable_usb_drive()`, so after
> the next reset the `CIRCUITPY` drive no longer appears over USB — that is
> what lets the Web Workflow write files. While the drive is mounted on a
> computer, Web Workflow uploads fail with HTTP 409. To get the drive back,
> use the USB serial console:
> `import microcontroller; microcontroller.on_next_reset(microcontroller.RunMode.SAFE_MODE); microcontroller.reset()`.

The Web Workflow then answers at `http://cpy-xxxxxx.local/` (the last 6 hex
digits of the MAC) or the board's IP. Log in with
`CIRCUITPY_WEB_API_PASSWORD`.

### 3. Register on The Things Network v3

Console: <https://console.thethingsnetwork.org/>

1. **Applications → + Create application** (cluster: EU1 for Europe).
2. **End devices → + Register end device → Manually**:
   - Activation: **Over-the-air activation (OTAA)**
   - LoRaWAN version: **MAC V1.0.3** (the E5 firmware 4.0.11 answers
     `AT+LW=VER` with `V103`)
   - Regional Parameters: **RP001 Regional Parameters 1.0.3 revision A**
   - **DevEUI**: the E5's factory value (`AT+ID=DevEui`, also `LORA_DEVEUI`)
   - **JoinEUI**: matches `LORA_JOINEUI` in `settings.toml`
   - **AppKey**: matches `LORA_APPKEY` in `settings.toml`
3. **Payload formatters → Uplink → Cayenne LPP** (built-in, no JS needed).

Moving the same E5 to another host board keeps its DevEUI, so the TTN device
stays as it is.

## Development loop

```bash
# Edit anything in src/ or code.py, then:
python3 tools/deploy.py --host <ip>
python3 tools/deploy.py --host <ip> --files code.py   # push a single file

# Watch the logs (auto-reconnects, like tail -f):
python3 tools/watch.py --host <ip> --seconds 60

# One-shot REPL interactions:
python3 tools/repl.py --host <ip> --reload           # Ctrl-D: restart code.py
python3 tools/repl.py --host <ip> --send 'print(1+1)'

# The same REPL in a browser:
./scripts/open_serial.sh <ip>                        # http://<ip>/cp/serial/
```

The host tools default to `pico.local` (a leftover of the first board),
overridable with `--host` or `$PICO_HOST`. mDNS names rarely resolve across
networks, so pass the IP; `GET http://<ip>/cp/version.json` (no auth) shows
which board answers. The tools read `CIRCUITPY_WEB_API_PASSWORD` from your
**local** `settings.toml`, else prompt.

`tools/deploy.py` PUTs every `.py` under `src/` plus `boot.py` and `code.py`
(always last) over the Web Workflow HTTP API. It never uploads
`settings.toml`. The board auto-reloads ~3 s after an upload — and every
reload is a new join (see the budget below).

In `wifi_window` / `deep_sleep` the board is only reachable while Wi-Fi is on:
for 10 minutes after power-on, or during a maintenance window.

## Maintenance window via downlink

In `wifi_window` and `deep_sleep`, Wi-Fi is off most of the time. To reach the
board without touching it, queue a downlink in the TTN Console (device →
**Messaging → Downlink**):

| FPort | Payload (hex) | Effect |
|---|---|---|
| `10` | `0A` | Wi-Fi on for 10 minutes (first byte = minutes, max 60) |
| `10` | *(empty)* | Wi-Fi on for 10 minutes |
| `10` | `00` | close an open window now |

LoRaWAN class A delivers a downlink only in the receive windows right after an
uplink, so it takes effect at the next uplink — within 5 minutes. The board
logs `[downlink] port 10 data 0A` and `[maint] Wi-Fi window open for 10 min`,
stays awake with Wi-Fi on, keeps sending on schedule, and goes back to sleep
when the window ends. No power-cycle and no join.

The window is checked only after each uplink, so it ends at the first uplink
after the requested minutes (10 min can become up to 15). **Verified on the
ESP32-S3 in `deep_sleep` (2026-11-25):** `0A` on FPort 10 brought the Web
Workflow back ~30 s after the uplink, uplinks continued in the same session,
and the board went back to deep sleep afterwards without a join. The parser
(`+MSGHEX: PORT: 10; RX: "0A"`, from the Seeed AT spec) accepts the line E5
firmware 4.0.11 sends; an unparseable line is ignored, it never breaks the
uplink. Sending downlinks needs an API key with
"write downlink application traffic", or the Console — the read-only key does
not allow it.

## LoRaWAN duty-cycle budget

| Setting | Value |
|---|---|
| Band | EU868 (`AT+DR=EU868`) |
| ADR | off (`AT+ADR=OFF`) |
| Data rate | DR5 = SF7BW125 (`AT+DR=5`) |
| Period | 5 min |
| Payload | 8 bytes Cayenne LPP (temperature + battery; 4 if one is missing) |
| Airtime / uplink | 51.5 ms for 4 bytes (TTN `consumed_airtime`, measured); ~62 ms for 8 bytes (calculated: +10 SF7 symbols) |
| **Airtime / day** | **~18 s** (TTN fair-use cap = 30 s/24 h ✓) |

Joins are extra and expensive: the E5 sends join-requests at SF11/SF12
(0.8–1.5 s each) regardless of `AT+DR=5`, so every reboot or rejoin costs as
much as ~29 uplinks. The headroom is roughly 10 joins per 24 h. Deep-sleep
wakes do **not** join — the E5 keeps its session while it sleeps.

**Do not** lift ADR or shorten the period without re-checking airtime. SF12
at 5 min would burn ~432 s/day — 14× over the cap.

`AT+DR` is overloaded on the LoRa-E5: `AT+DR=EU868` selects the **band**,
`AT+DR=5` selects the **data rate**. `code.py` sends both, in that order and
after `AT+ADR=OFF`, because selecting a band resets the data rate to the band
default and ADR would let the network move it again. At boot the module is
queried with a bare `AT+DR`, and a mismatch prints a `WARNING`.

> **Verified on hardware** (E5 firmware 4.0.11, 2026-11-22): `AT+DR` answers
> `+DR: EU868 DR5  SF7  BW125K`, boot logs `data rate confirmed`, and TTN
> shows uplinks at SF7BW125.

## Power consumption

`LORA_POWER_MODE` in `settings.toml`:

| `LORA_POWER_MODE` | Wi-Fi / Web Workflow | Board between uplinks |
|---|---|---|
| `always_on` *(default)* | always up | awake, 1 s sleep slices |
| `wifi_window` | 10 min after power-on and during maintenance windows | awake, Wi-Fi off |
| `deep_sleep` | 10 min after power-on and during maintenance windows | **deep sleep**; `code.py` restarts on every wake |

In every mode the LoRa-E5 goes to sleep with `AT+LOWPOWER` after each uplink
and is woken by the next command; it keeps its LoRaWAN session. In
`deep_sleep` the E5 stays powered while the ESP32 sleeps, so a wake skips init
and join and sends straight away.

**Measured draw in `deep_sleep`** (2026-11-27, USB-C power meter at 100
samples/s between a 5 V power bank and the XIAO, no battery; medians from
`python3 tools/power_report.py <log.sqlite> --svg <chart.svg>`). Two ways
to give the board its Wi-Fi credentials, measured one after the other:

| | `CIRCUITPY_WIFI_*` (2.8 h, 30 cycles) | `LORA_WIFI_*` (1.4 h, 14 cycles) |
|---|---|---|
| Boot | 1.8 s · 35 mA · 65 mA·s | 1.8 s · 35 mA · 64 mA·s |
| Wi-Fi join by the firmware | 4.4 s · 85 mA · 374 mA·s | — |
| `code.py`: sensor, LoRa uplink, RX windows, … | 11.2 s · 59 mA · 653 mA·s | 11.5 s · 58 mA · 669 mA·s |
| ↳ the LoRa transmission itself | 0.05 s · +57 mA · 3 mA·s | 0.05 s · +56 mA · 3 mA·s |
| Before deep sleep | 4.6 s · 82 mA · 379 mA·s | 1.1 s · 52 mA · 58 mA·s |
| **Whole wake** | **22.0 s · 1468 mA·s (0.41 mAh)** | **14.4 s · 791 mA·s (0.22 mAh)** |
| Deep sleep | 278 s, below 1 mA | 287 s, below 1 mA |
| **Cycle average** | **4.9 mA** | **2.6 mA** |

![Board current over two deep-sleep cycles, LORA_WIFI_*](docs/power-cycle-production.svg)

<details><summary>The same with <code>CIRCUITPY_WIFI_*</code></summary>

![Board current over two deep-sleep cycles, CIRCUITPY_WIFI_*](docs/power-cycle.svg)

</details>

In these numbers:

- **The radio is not the problem.** The uplink is 50 ms of the wake.
  Being awake is what costs: 58 mA for the CPU running `code.py`.
- **`CIRCUITPY_WIFI_*` costs 46 % of every wake:** the firmware's Wi-Fi
  join (4.4 s at 85 mA) and a ~90 mA step of ~3.5 s before the sleep, which
  disappears with `LORA_WIFI_*` (so it is Wi-Fi-related too).
- **The wakes are very regular:** 789–793 mA·s each with `LORA_WIFI_*`.
- **About 6 s of `code.py` are not explained yet.** The TX comes 5.4 s
  into the wake and the RX windows close ~2 s later, but the board stays
  at 58 mA until 13.3 s — about 340 mA·s, 43 % of a `LORA_WIFI_*` wake.
  That is the next thing to shorten; without it the average would be
  about 1.5 mA.
- **A power-on costs a lot:** the 10-minute service window after a cold
  boot (Wi-Fi on, awake) is 644 s at 40 mA, 26 000 mA·s — as much as 33
  production wakes.
- **The deep-sleep floor is below this meter's 1 mA resolution.** A µA
  figure needs a different instrument, and the battery measurement is still
  open (see the bring-up checklist). At 2.6 mA a 1000 mAh cell would last
  about 16 days, assuming the board draws about the same current from the
  LiPo as from USB.
- **The sleep clock depends on the configuration:** with `LORA_WIFI_*` the
  uplinks came every 301.35 s (TTN, 17 gaps) with the 12910 ppm measured
  under `CIRCUITPY_WIFI_*`; `tools/uplink_report.py` says ~8360 ppm
  centres it. Re-measure `LORA_SLEEP_CLOCK_PPM` after changing the Wi-Fi
  keys (see [Uplink timing](#uplink-timing-in-deep-sleep)).

**Wi-Fi on every wake — choose how the board gets its Wi-Fi credentials:**

- `CIRCUITPY_WIFI_SSID` / `CIRCUITPY_WIFI_PASSWORD`: the firmware connects at
  *every* boot, including every deep-sleep wake, before `code.py` switches it
  off again. Simple and the Web Workflow is guaranteed, but it costs an
  association every 5 minutes, which almost doubles the charge per wake
  (measured 2026-11-27, above).
- `LORA_WIFI_SSID` / `LORA_WIFI_PASSWORD` instead: the firmware stays off
  the air, and `code.py` connects only for the power-on window and for
  maintenance. **But the Web Workflow does not start** on such a connection
  (CircuitPython 10.3.2 starts it only with `CIRCUITPY_WIFI_SSID`; verified
  2026-11-25), so a maintenance window gives Wi-Fi with nothing to connect
  to, and the board can only be changed over USB. Use this only for a node
  that is finished.

**USB and deep sleep:** while USB-C is connected to a computer (or a REPL is
attached over the Web Workflow), CircuitPython only *simulates* deep sleep.
Measure on battery, with USB unplugged.

## Uplink timing in deep sleep

`time.monotonic()` starts over at every deep-sleep wake, so `code.py` can't
see how long the boot before it took, and a sleep of "period minus the time
awake" drifted by about +5.7 s per cycle (305.65 s gaps overnight, +68 s per
hour). The fix has two parts, both in `src/schedule.py`:

1. **An absolute grid of wake slots.** Before sleeping, the board stores
   the RTC time of the slot it will wake at in `alarm.sleep_memory`
   (7 bytes: a magic byte and the slot in integer milliseconds). Each wake
   sleeps until the slot after that one, so a slow boot or a slow uplink
   delays that uplink only and doesn't carry over. This works because the
   ESP32-S3's RTC keeps running through deep sleep. A wake far from its
   stored slot (or one with no slot stored) falls back to the old fixed
   sleep.
2. **A sleep-clock correction.** The RTC and the wake alarm both run from
   the ESP32-S3's internal RC oscillator in deep sleep. On this board that
   clock is about 1.3% fast, so the grid alone gave 296.2 s gaps. The board
   can't detect this itself, so the error is measured from TTN's receive
   times, and `LORA_SLEEP_CLOCK_PPM` stretches the grid to match.

All slot arithmetic uses integers. CircuitPython floats are single
precision: at `time.time()` ≈ 9.5e8 a float resolves only 64 s, and an
early float version produced gaps of 211–401 s.

**Measured over 24 h** (2026-11-25/26, USB power bank,
`LORA_SLEEP_CLOCK_PPM = "12760"`, one session, no join), from
`tools/uplink_report.py`:

| | Fixed sleep | Grid only | Grid + correction |
|---|---|---|---|
| Mean gap | 305.65 s | 296.22 s | **299.96 s** (284 gaps) |
| Drift | +68 s/h | −45 s/h | **−0.5 s/h** (−12.4 s in 23.8 h) |

The gaps vary by ±1 s (standard deviation 0.74 s, all between 297.3 and
302.2 s). That is the boot and Wi-Fi association before each uplink, and it
doesn't accumulate: the phase against an ideal 300 s grid moved
steadily from 0 to −13 s over the day. Every local hour averaged
299.8–300.1 s, at night too. Interval and chip temperature don't correlate
(r = 0.04 over 24–28 °C). The residual −144 ppm means the clock is 12906 ppm
fast, so `"12910"` would centre it. Indoors that is not worth a power-cycle;
outdoors, where the temperature swings more, re-measure.

To measure, let the node run in `deep_sleep` for a few hours, then:

```bash
python3 tools/uplink_report.py --app <ttn-app-id> --hours 24 --anchor-fcnt 3 --ppm 12760
```

The tool needs a TTN API key with Storage Integration read rights,
`TTN_API_KEY` in the **local** `settings.toml` (never on the board). See
[`tools/README.md`](tools/README.md).

## Repo layout

```
code.py              # entrypoint — Wi-Fi, LoRa init, join, uplink loop, power modes
boot.py              # storage.disable_usb_drive() — hands the FS to CP + workflow
settings.toml        # gitignored — Wi-Fi creds, LoRaWAN AppKey, power mode
settings.toml.example
CLAUDE.md            # architecture notes for Claude Code
src/
  board_hw.py        # per-board pins: E5 UART, battery sense, deep-sleep support
  lora_e5.py         # AT command driver (custom), incl. downlink parsing
  cayennelpp.py      # Cayenne LPP encoder (no hardware imports — host-testable)
  uplink.py          # payload composition + send
  config.py          # settings.toml reader (parses the file directly)
  schedule.py        # deep-sleep wake-slot grid (pure, host-testable)
tools/
  deploy.py          # host-side HTTP uploader
  watch.py           # tail the REPL over WebSocket, auto-reconnecting
  repl.py            # one-shot REPL commands / Ctrl-D reload
  uplink_report.py   # uplink timing from TTN Storage (drift, sleep-clock ppm)
  power_report.py    # wake-up phases and charge from a USB power-meter log, SVG chart
scripts/
  bootstrap.sh       # re-fetch CircuitPython bundle zip into lib/
  open_serial.sh     # open the /cp/serial/ REPL in a browser
docs/
  pinout.md          # wiring, schematic, power, LoRa-E5 UART defaults
  bringup-esp32s3.md # hardware bring-up checklist for the XIAO ESP32-S3
  power-cycle*.svg   # measured current over two deep-sleep cycles
lib/                 # CircuitPython libraries — currently empty
```

## Gotchas

- **Editing `settings.toml` requires a hard reset** (power-cycle). A soft
  reload silently keeps the old values.
- **Web Workflow is HTTP-only**, password in HTTP Basic Auth. **LAN only.**
- **`microcontroller.cpu.temperature` is the chip, not the air.** On the Pico
  2 W, idling awake, it read 33–40 °C. Deep sleep between readings brings it
  closer to ambient, but for real air temperature add an I²C sensor on D4/D5
  (SHT4x, BME280). If a build returns `None`, the temperature channel is
  omitted rather than crashing.
- **The battery reading needs the divider.** Without it the ADC floats; values
  outside 2.5–4.6 V are reported as `n/a` and the battery channel is omitted.
- **The hardware watchdog is disabled.** On CP 10.2.1 (Pico 2 W),
  `microcontroller.watchdog` with `mode=RESET` could fire immediately at boot,
  causing a reset loop. Not re-tested on the ESP32-S3.
- **`AT+MSGHEX` vs `AT+CMSGHEX`**: unconfirmed vs confirmed. This project
  uses unconfirmed.
- **`ATE0` is not supported** on E5 firmware 4.0.11 (`+AT: ERROR(-11)`); the
  two retries logged at boot are harmless.
- **Frame counter resets on every join.** After a power-cycle the TTN console
  shows a new session starting at `f_cnt` 0.

## Troubleshooting

**Is the board alive while Wi-Fi is off?** Watch TTN, not the REPL: Console →
device → Live data, or the Storage Integration / MQTT API. Uplinks every
~300 s with the same `dev_addr` and a continuous `f_cnt` mean the deep-sleep
cycle works; a new `dev_addr` means it rejoined.

**`code.py` stopped and Wi-Fi is off.** Power-cycle, then within the 10-minute
window run
`python3 tools/repl.py --host <ip> --send 'import supervisor;print(supervisor.get_previous_traceback())'`.

**Expected output with the E5 unwired** — healthy, not a fault:

```
-- retry 1/2 for 'ATE0'
-- retry 1/3 for 'AT'
[init] LoRa-E5 not responding: timeout waiting for ('+AT',) ...; retry in 5s
```

This path deliberately does *not* consume the join backoff.

**The device can drift from the repo.** `deploy.py` pushes repo → device
only. Compare before deploying if in doubt (`GET /fs/<path>` with the same
auth header).

## Legacy: Raspberry Pi Pico 2 W

The node started on a Raspberry Pi Pico 2 W, and `src/board_hw.py` still
supports it (UART0 on GP0/GP1). Two limits made us move: CircuitPython 10.3.2
for the Pico 2 W has **no `alarm` module**, so `deep_sleep` falls back to
`wifi_window`; and the board drew **~30 mA** with Wi-Fi off (60 mA with Wi-Fi
on), measured on 2026-11-23. Wiring: [`docs/pinout.md`](docs/pinout.md#legacy-raspberry-pi-pico-2-w).

## References

- CircuitPython on the XIAO ESP32-S3: <https://circuitpython.org/board/seeed_xiao_esp32s3/>
- XIAO ESP32-S3 (Plus) wiki: <https://wiki.seeedstudio.com/xiao_esp32s3_getting_started>
- Wio-E5 mini wiki: <https://wiki.seeedstudio.com/LoRa_E5_mini>
- Web Workflow: <https://docs.circuitpython.org/en/latest/docs/workflows.html>
- Deep sleep in CircuitPython: <https://learn.adafruit.com/deep-sleep-with-circuitpython>
- LoRa-E5 AT command spec: <https://files.seeedstudio.com/products/SenseCAP/LoRa-E5%20mini%20module/LoRa-E5%20AT%20Command%20Specification_V1.1%20.pdf>
- TTN v3 OTAA: <https://www.thethingsnetwork.org/docs/devices/adding/>
- Cayenne LPP: <https://developers.mydevices.com/cayenne/docs/lora/>
