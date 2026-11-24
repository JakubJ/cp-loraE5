# cp-loraE5 — Pico 2W + LoRa-E5 mini → The Things Network

> [!IMPORTANT]
> **The node is moving to a Seeed XIAO ESP32-S3 Plus — see the
> [`esp32-s3` branch](https://github.com/JakubJ/cp-loraE5/tree/esp32-s3).**
> That branch adds real deep sleep between uplinks, battery-voltage sensing
> and maintenance downlinks, and still supports the Pico 2W. Its
> ESP32-specific parts are not yet verified on hardware. This `main` branch
> describes the original Pico 2W-only version.

Standalone LoRaWAN sensor node. A **Raspberry Pi Pico 2W** (CircuitPython 10.x)
reads its own die temperature every five minutes and uplinks it over a **Seeed
LoRa-E5 mini** on UART to **The Things Network v3** (Cayenne LPP payload). It
also attempts a supply-voltage reading, but `cpu.voltage` returns `None` on
RP2350, so that channel is currently omitted from the payload.

Development is **Wi-Fi only**: edit code locally, push to the Pico over the
built-in Adafruit Web Workflow, watch the REPL over the same workflow's
WebSocket. No USB *data* connection after the one-time UF2 flash — the cable
stays plugged in, but only as the 5 V supply for both boards. (The optional
power-saving modes switch Wi-Fi off after a 10-minute window — see
[Power consumption](#power-consumption).)

## Hardware

- Raspberry Pi **Pico 2W** (RP2350, Wi-Fi)
- Seeed **LoRa-E5 mini** (LoRaWAN 1.0.3, EU868)
- 4 jumper wires
- USB cable + 5 V supply — stays connected, powering both boards

### Wiring (Pico 2W ↔ LoRa-E5 mini)

One USB cable, into the **Pico 2W**. The Pico passes the raw 5 V USB rail out
on `VBUS`; each board then runs its own regulator for its own 3.3 V demand.

| Pico 2W pin | Physical | → | LoRa-E5 mini |
|---|---|---|---|
| `VBUS` (5 V from USB) | 40 | → | `5V` / `VIN` (regulator input) |
| `GND` | 38 | → | `GND` |
| `GP0` (UART0 TX) | 1 | → | `RX` |
| `GP1` (UART0 RX) | 2 | ← | `TX` |

Both sides are 3.3 V logic — **no level shifter**. Cross TX↔RX. The E5 has no
EN pin to drive; UART is live at reset.

> **Check the E5 supply pin with a meter before applying 5 V.** The board breaks
> out both a regulator input and the module's 3.3 V rail; 5 V into the latter
> destroys the STM32WLE5. Procedure in [`docs/pinout.md`](docs/pinout.md).

**Do not plug both USB ports at once.** The E5's USB-C runs through a
USB-to-UART bridge on the same pins the Pico drives, so a second cable both ties
two 5 V rails together and puts a competing driver on the UART. The Pico's port
is also the BOOTSEL and safe-mode recovery path, which is why the cable goes
there.

Full pin map: [`docs/pinout.md`](docs/pinout.md).

## First-time setup

### 1. Flash CircuitPython (one-time, manual)

1. Hold **BOOTSEL** on the Pico 2W, plug USB.
2. The board mounts as `RPI-RP2`.
3. Drag
   [`adafruit-circuitpython-raspberry_pi_pico2_w-en_US-10.2.1.uf2`](https://circuitpython.org/board/raspberry_pi_pico2_w/)
   onto it.
4. The board reboots as `CIRCUITPY`. One more USB step follows (step 2),
   then you are on Wi-Fi for good.

### 2. Configure Wi-Fi + LoRaWAN secrets

```bash
# On your laptop: copy the template, fill in real values.
cp settings.toml.example settings.toml
$EDITOR settings.toml
```

Copy `settings.toml` to the `CIRCUITPY` drive over USB (one last USB
interaction), then **power-cycle the Pico** (hard reset).

> **Order matters.** `boot.py` calls `storage.disable_usb_drive()`, so once it
> is deployed the `CIRCUITPY` drive no longer appears over USB. Copy
> `settings.toml` *before* deploying `boot.py` — i.e. straight after the UF2
> flash, while the drive is still visible. If you need the drive back later,
> boot into **safe mode** (`boot.py` is skipped there) or edit `settings.toml`
> over the Web Workflow instead.

Web Workflow comes up at `http://<pico>.local/`. Enter the password you set
in `CIRCUITPY_WEB_API_PASSWORD`.

### 3. Register on The Things Network v3

Console: https://console.thethingsnetwork.org/

1. **Applications → + Create application** (tenant: EU1 for Europe).
2. **End devices → + Register end device → Manually**:
   - Activation: **Over-the-air activation (OTAA)**
   - LoRaWAN version: **MAC V1.0.3** (the E5 firmware 4.0.11 answers
     `AT+LW=VER` with `V103`)
   - Regional Parameters: **RP001 Regional Parameters 1.0.3 revision A**
   - **DevEUI**: paste the value you put in `settings.toml` (matches the E5)
   - **JoinEUI**: matches `LORA_JOINEUI` in `settings.toml`
   - **AppKey**: matches `LORA_APPKEY` in `settings.toml`
3. **Payload formatters → Uplink → Cayenne LPP** (built-in, no JS needed).

## Development loop

```bash
# Edit anything in src/ or code.py, then:
python3 tools/deploy.py
python3 tools/deploy.py --files code.py      # push a single file

# Watch the logs from the terminal (auto-reconnects, like tail -f):
python3 tools/watch.py --seconds 60

# Or one-shot REPL interactions:
python3 tools/repl.py --reload               # Ctrl-D: restart code.py
python3 tools/repl.py --send 'print(1+1)'

# Or read the same REPL in a browser:
./scripts/open_serial.sh    # opens http://<pico>.local/cp/serial/
```

All host tools default to `pico.local`; override with `--host` or `$PICO_HOST`.
They read `CIRCUITPY_WEB_API_PASSWORD` from your **local** `settings.toml`,
else prompt.

`tools/deploy.py` PUTs every `.py` under `src/` plus `code.py` and `boot.py`
over the Web Workflow HTTP API (Basic Auth), creating parent directories as
needed. It never uploads `settings.toml` — secrets go over USB once. The Pico
auto-reloads within ~3 seconds.

`tools/watch.py` and `tools/repl.py` speak the Web Workflow's WebSocket REPL
with a hand-rolled client; CircuitPython closes the socket ~0.4 s after the
last byte, so both reconnect in a loop. That is normal, not an error.

## Repo layout

```
code.py              # entrypoint — Wi-Fi wait, LoRa init, join, uplink loop
boot.py              # storage.disable_usb_drive() — hands the FS to CP + workflow
settings.toml        # gitignored — Wi-Fi creds, LoRaWAN AppKey, power mode
settings.toml.example
CLAUDE.md            # architecture notes for Claude Code
src/
  lora_e5.py         # AT command driver (custom)
  cayennelpp.py      # Cayenne LPP encoder (no hardware imports — host-testable)
  uplink.py          # payload composition + send
  config.py          # settings.toml reader (parses the file directly)
tools/
  deploy.py          # host-side HTTP uploader
  watch.py           # tail the REPL over WebSocket, auto-reconnecting
  repl.py            # one-shot REPL commands / Ctrl-D reload
scripts/
  bootstrap.sh       # re-fetch CircuitPython bundle zip into lib/
  open_serial.sh     # open the /cp/serial/ REPL in a browser
docs/
  pinout.md          # wiring + LoRa-E5 UART defaults
lib/                 # CircuitPython libraries — currently empty
```

## LoRaWAN duty-cycle budget

| Setting | Value |
|---|---|
| Band | EU868 (`AT+DR=EU868`) |
| ADR | off (`AT+ADR=OFF`) |
| Data rate | DR5 = SF7BW125 (`AT+DR=5`) |
| Period | 5 min |
| Payload | 4 bytes Cayenne LPP (temperature only; 8 with voltage) |
| Airtime / uplink | 51.5 ms (TTN `consumed_airtime`, measured) |
| **Airtime / day** | **~15 s** (TTN fair-use cap = 30 s/24 h ✓) |

Joins are extra and expensive: the E5 sends join-requests at SF11/SF12
(0.8–1.5 s each) regardless of `AT+DR=5`, so every reboot or rejoin costs as
much as ~29 uplinks. The headroom is roughly 10 joins per 24 h.

**Do not** lift ADR or shorten the period without re-checking airtime. SF12
at 5 min would burn ~432 s/day — 14× over the cap.

`AT+DR` is overloaded on the LoRa-E5: `AT+DR=EU868` selects the **band**,
`AT+DR=5` selects the **data rate**. `code.py` sends both, in that order and
after `AT+ADR=OFF`, because selecting a band resets the data rate to the band
default and ADR would let the network move it again.

At boot the module is queried with a bare `AT+DR` and the result is logged:

```
[init] data rate confirmed: DR5
```

A mismatch prints a `WARNING` instead, so an unexpected spreading factor shows
up in the REPL rather than silently burning airtime. The check is non-fatal —
a firmware that answers in an unexpected shape will not stop the node joining.

> **Verified on hardware** (E5 firmware 4.0.11, 2026-11-22): `AT+DR` answers
> `+DR: EU868 DR5  SF7  BW125K`, boot logs `data rate confirmed: DR5`, and TTN
> shows uplinks at SF7BW125. If a boot ever warns instead, the airtime figures
> above do not hold.

## Power consumption

Between uplinks the node idles at roughly **55 mA** (estimate: Wi-Fi ~30 mA,
RP2350 ~20 mA, LoRa-E5 ~6 mA), about 1.3 Ah per day. The uplink itself is
negligible (< 0.01 mAh), so savings have to come from the idle time.
`LORA_POWER_MODE` in `settings.toml` selects how hard the node saves:

| `LORA_POWER_MODE` | Wi-Fi / Web Workflow | Pico between uplinks |
|---|---|---|
| `always_on` *(default)* | always up | awake, 1 s sleep slices |
| `wifi_window` | up 10 min after power-on, then off until the next power-cycle | awake |
| `deep_sleep` | up 10 min after power-on, then off | deep sleep; `code.py` restarts on every wake. **Needs the `alarm` module — CircuitPython 10.3.2 for the Pico 2 W has none, so this mode currently behaves like `wifi_window`** |

In every mode the LoRa-E5 is put to sleep with `AT+LOWPOWER` after each
uplink and woken by the next command; it keeps its LoRaWAN session, so no
rejoin is needed. In `deep_sleep` the E5 stays powered while the Pico sleeps,
so a wake skips init and join and sends straight away. Only a power-on (or a
lost session) joins, which keeps the join airtime in budget.

To deploy or watch logs in `wifi_window` / `deep_sleep`, power-cycle the board
and use the 10-minute window (every power-cycle costs one join). Switching
modes means editing `settings.toml`, so the usual hard power-cycle applies.

> **Verified on hardware** (2026-11-23, CircuitPython 10.3.2, E5 firmware
> 4.0.11, power bank): E5 sleep works, and with Wi-Fi switched off after the
> window the uplinks keep coming every 300 s in the same session, no rejoin.
> **Real deep sleep is not available:** this CircuitPython build for the
> Pico 2 W (RP2350) has no `alarm` module (`help("modules")` on the board).
> `deep_sleep` therefore prints a warning at boot and falls back to
> `wifi_window`; before that fallback existed, the missing module crashed
> `code.py` when the window closed and the uplinks stopped. Expected saving
> without deep sleep: Wi-Fi (~30 mA) and E5 (~6 mA), so roughly 20–25 mA
> instead of ~55 mA — an estimate, not yet measured. Real deep sleep would
> need a firmware with `alarm` for RP2350, or a hardware power timer.

## Gotchas

- **Editing `settings.toml` requires a hard reset.** Soft reload silently
  ignores changes — and you keep running with the old config, which is the
  worst kind of bug to debug.
- **Web Workflow is HTTP-only**, password in HTTP Basic Auth. **LAN only.**
  Use Tailscale / WireGuard / `ssh -L 8080:pico.local:80` for remote access.
- **First-boot captive portal** at `http://192.168.4.1` if Wi-Fi creds are
  wrong — this is the recovery path, *not* a brick.
- **`microcontroller.cpu.temperature` is die temperature**, typically
  40–70 °C depending on load and ambient (measured 40.2 °C idle on a Pico 2W).
  Not ambient. If you want ambient, add an external sensor (DS18B20 / TMP36).
- **`microcontroller.cpu.voltage` returns `None` on RP2350** (CircuitPython
  10.2.1). The encoder omits the voltage channel when it is `None`, so uplinks
  are 4 bytes / 1 channel today, not 8 / 2. Both paths are kept working — if a
  future firmware exposes the reading, the second channel reappears on its own.
- **The hardware watchdog is intentionally disabled.** On CP 10.2.1,
  `microcontroller.watchdog` with `mode=RESET` can fire immediately at boot
  regardless of the timeout, producing a reset loop. `LoraE5` still accepts a
  `watchdog=` kwarg, but it is a no-op. Do not re-enable without hardware
  testing; CP's auto-reload is the crash-safety net.
- **`boot.py` disables the USB drive**, so `CIRCUITPY` will not mount over USB.
  Use the Web Workflow, or boot into safe mode to get the drive back.
- **`AT+MSGHEX` vs `AT+CMSGHEX`**: unconfirmed vs confirmed. This project
  uses unconfirmed; confirmed is for actuators where you need acks.
- **`ATE0` is not supported** on E5 firmware 4.0.11 (`+AT: ERROR(-11)`); the
  module doesn't echo anyway, so the two retries logged at boot are harmless.
- **Frame counter resets on power-cycle.** The TTN console may briefly
  reject uplinks after a reboot — wait a second frame.

## Troubleshooting

**Symptom: the board looks like it reboots constantly and never mentions the
LoRa-E5.** Check that `code.py` on the device is not truncated. A PUT that is
interrupted mid-write leaves a 0-byte file, and an empty `code.py` makes
CircuitPython idle and re-run, which reads like a boot loop. Compare the device
against the repo:

```bash
python3 - <<'EOF'
import sys, urllib.request, hashlib; sys.path.insert(0, "tools")
import deploy
from pathlib import Path
HOST = "pico.local"
auth = deploy._basic_auth_header(deploy.read_password(HOST))
for rel in deploy.DEFAULT_FILES:
    r = urllib.request.urlopen(urllib.request.Request(
        f"http://{HOST}/fs/{rel}", headers={"Authorization": auth}), timeout=8).read()
    l = Path(rel).read_bytes()
    print(f"{rel:<22} {len(l):>5}B {'SAME' if r == l else '*** DIFFERS ***'}")
EOF
```

**Is it actually rebooting?** `microcontroller.cpu.reset_reason` tells you
(`POWER_ON` means it has not reset since power-up). A real reset also drops the
Web Workflow for a few seconds while Wi-Fi re-associates, so a steady stream of
HTTP 200s from `/cp/version.json` rules one out.

**Expected output with the E5 unwired** — this is healthy, not a fault:

```
-- retry 1/2 for 'ATE0'
-- retry 1/3 for 'AT'
[init] LoRa-E5 not responding: timeout waiting for ('OK',) ...; retry in 5s
```

The cycle repeats about every 15 s: the AT timeouts themselves cost ~10 s
(ATE0 2x1 s + AT 3x2 s) before the 5 s sleep. This path deliberately does *not*
consume the join backoff.

**The device can drift from the repo.** `deploy.py` pushes repo -> device only,
and never pulls. If someone edits a file through the Web Workflow editor, the
next deploy silently overwrites it. Compare before deploying if in doubt.

## References

- CircuitPython on Pico 2W: <https://circuitpython.org/board/raspberry_pi_pico2_w/>
- Web Workflow: <https://docs.circuitpython.org/en/latest/docs/workflows.html>
- LoRa-E5 AT command spec: <https://files.seeedstudio.com/products/SenseCAP/LoRa-E5%20mini%20module/LoRa-E5%20AT%20Command%20Specification_V1.1%20.pdf>
- TTN v3 OTAA: <https://www.thethingsnetwork.org/docs/devices/adding/>
- Cayenne LPP: <https://developers.mydevices.com/cayenne/docs/lora/>
