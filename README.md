# cp-loraE5 — Pico 2W + LoRa-E5 mini → The Things Network

Standalone LoRaWAN sensor node. A **Raspberry Pi Pico 2W** (CircuitPython 10.x)
reads its own die temperature and supply voltage every five minutes and
uplinks them over a **Seeed LoRa-E5 mini** on UART to **The Things Network v3**
(Cayenne LPP payload).

Development is **Wi-Fi only**: edit code locally, push to the Pico over the
built-in Adafruit Web Workflow, watch the REPL over the same workflow's
WebSocket. No USB after the one-time UF2 flash.

## Hardware

- Raspberry Pi **Pico 2W** (RP2350, Wi-Fi)
- Seeed **LoRa-E5 mini** (LoRaWAN 1.0.2, EU868)
- 4 jumper wires, USB cable (one-time use)

### Wiring (Pico 2W ↔ LoRa-E5 mini)

| Pico 2W pin | → | LoRa-E5 mini |
|---|---|---|
| `GP0` (UART0 TX) | → | `RX` |
| `GP1` (UART0 RX) | → | `TX` |
| `GND` | → | `GND` |
| `3V3(OUT)` | → | `VCC` |

Both sides are 3.3 V — **no level shifter**. Cross TX↔RX. The E5 has no EN pin
to drive; UART is live at reset.

Full pin map: [`docs/pinout.md`](docs/pinout.md).

## First-time setup

### 1. Flash CircuitPython (one-time, manual)

1. Hold **BOOTSEL** on the Pico 2W, plug USB.
2. The board mounts as `RPI-RP2`.
3. Drag
   [`adafruit-circuitpython-raspberry_pi_pico2_w-en_US-10.2.1.uf2`](https://circuitpython.org/board/raspberry_pi_pico2_w/)
   onto it.
4. The board reboots as `CIRCUITPY`. **Done — never touch USB again.**

### 2. Configure Wi-Fi + LoRaWAN secrets

```bash
# On your laptop: copy the template, fill in real values.
cp settings.toml.example settings.toml
$EDITOR settings.toml
```

Copy `settings.toml` to the `CIRCUITPY` drive over USB (one last USB
interaction), then **power-cycle the Pico** (hard reset).

Web Workflow comes up at `http://<pico>.local/`. Enter the password you set
in `CIRCUITPY_WEB_API_PASSWORD`.

### 3. Register on The Things Network v3

Console: https://console.thethingsnetwork.org/

1. **Applications → + Create application** (tenant: EU1 for Europe).
2. **End devices → + Register end device → Manually**:
   - Activation: **Over-the-air activation (OTAA)**
   - LoRaWAN version: **MAC V1.0.2**
   - Regional Parameters: **PHY V1.0.2 REV B**
   - **DevEUI**: paste the value you put in `settings.toml` (matches the E5)
   - **JoinEUI**: matches `LORA_JOINEUI` in `settings.toml`
   - **AppKey**: matches `LORA_APPKEY` in `settings.toml`
3. **Payload formatters → Uplink → Cayenne LPP** (built-in, no JS needed).

## Development loop

```bash
# Edit anything in src/ or code.py, then:
python3 tools/deploy.py

# Open the REPL in your browser to see logs:
./scripts/open_serial.sh    # opens http://<pico>.local/cp/serial/
```

`tools/deploy.py` pushes every `.py` under `src/` plus `code.py` and `boot.py`
over the Web Workflow HTTP API (Basic Auth). The Pico auto-reloads within
~3 seconds.

## Repo layout

```
code.py              # entrypoint — Wi-Fi wait, LoRa init, uplink loop
boot.py              # intentionally empty
settings.toml        # gitignored — Wi-Fi creds + LoRaWAN AppKey
settings.toml.example
src/
  lora_e5.py         # ~80-line AT command driver (custom)
  cayennelpp.py      # ~10-line encoder
  uplink.py          # payload composition + send
  config.py          # typed settings.toml reader
tools/
  deploy.py          # host-side HTTP uploader
scripts/
  bootstrap.sh       # re-fetch CircuitPython bundle zip into lib/
  open_serial.sh     # open the /cp/serial/ REPL in a browser
docs/
  pinout.md          # wiring + LoRa-E5 UART defaults
```

## LoRaWAN duty-cycle budget

| Setting | Value |
|---|---|
| Region | EU868, SF7 fixed (`AT+DR=5`, `AT+ADR=OFF`) |
| Period | 5 min |
| Payload | ~6 bytes Cayenne LPP (2 channels) |
| Airtime / uplink | ~0.06 s |
| **Airtime / day** | **~17 s** (TTN fair-use cap = 30 s/24 h ✓) |

**Do not** lift ADR or shorten the period without re-checking airtime. SF12
at 5 min would burn ~432 s/day — 14× over the cap.

## Gotchas

- **Editing `settings.toml` requires a hard reset.** Soft reload silently
  ignores changes — and you keep running with the old config, which is the
  worst kind of bug to debug.
- **Web Workflow is HTTP-only**, password in HTTP Basic Auth. **LAN only.**
  Use Tailscale / WireGuard / `ssh -L 8080:pico.local:80` for remote access.
- **First-boot captive portal** at `http://192.168.4.1` if Wi-Fi creds are
  wrong — this is the recovery path, *not* a brick.
- **`microcontroller.cpu.temperature` is die temperature**, typically
  50–70 °C at idle. Not ambient. If you want ambient, add an external
  sensor (DS18B20 / TMP36).
- **`AT+MSGHEX` vs `AT+CMSGHEX`**: unconfirmed vs confirmed. This project
  uses unconfirmed; confirmed is for actuators where you need acks.
- **LoRa-E5 echoes commands by default**; we send `ATE0` once at boot to
  silence echo.
- **Frame counter resets on power-cycle.** The TTN console may briefly
  reject uplinks after a reboot — wait a second frame.

## References

- CircuitPython on Pico 2W: <https://circuitpython.org/board/raspberry_pi_pico2_w/>
- Web Workflow: <https://docs.circuitpython.org/en/latest/docs/workflows.html>
- LoRa-E5 AT command spec: <https://files.seeedstudio.com/products/SenseCAP/LoRa-E5%20mini%20module/LoRa-E5%20AT%20Command%20Specification_V1.1%20.pdf>
- TTN v3 OTAA: <https://www.thethingsnetwork.org/docs/devices/adding/>
- Cayenne LPP: <https://developers.mydevices.com/cayenne/docs/lora/>
