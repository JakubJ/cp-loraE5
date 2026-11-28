# Pinout, power & UART defaults

Hardware: **Seeed XIAO ESP32-S3 Plus** + **Seeed Wio-E5 mini** (LoRa-E5 mini),
on a single-cell LiPo. The original Raspberry Pi Pico 2 W wiring is kept at the
end ([Legacy](#legacy-raspberry-pi-pico-2-w)); the code still supports it.

Pin choices live in `src/board_hw.py` and can be overridden in `settings.toml`
(`LORA_UART_TX`, `LORA_UART_RX`, `LORA_BATTERY_PIN`, `LORA_BATTERY_DIVIDER`).

## Schematic

```
                         XIAO ESP32-S3 Plus
                      ┌──────────────────────┐
   LiPo 1S (+) ──────►│ BAT+  (back pad)     │
   LiPo 1S (−) ──────►│ BAT−  (back pad)     │      Wio-E5 mini (LoRa-E5 mini)
                      │                      │      ┌────────────────────────┐
                      │ 3V3 ●────────────────┼──┬───┼─● 3V3  (module rail,    │
                      │                      │  │   │        NOT 5V / VIN)   │
                      │                      │ ═╪═ C1 100 µF + C2 100 nF      │
                      │                      │  │   │                        │
                      │ GND ●────────────────┼──┴───┼─● GND                  │
                      │                      │      │                        │
                      │ D0 / GPIO1  (TX) ●───┼──┬───┼─► RX                   │
                      │                      │ [R1] │                        │
                      │                      │  └─ 3V3  (R1 = 100 kΩ pull-up) │
                      │ D1 / GPIO2  (RX) ●◄──┼──────┼── TX                   │
                      │                      │      └────────────────────────┘
                      │ D3 / GPIO4  (ADC) ●──┼──┐
                      └──────────────────────┘  │   Battery sense (1:2)
                                                │
              BAT+ ──[R2 1 MΩ]──────────────────┼──[R3 1 MΩ]── GND
                                                │
                                               ═╪═ C3 100 nF to GND
```

| XIAO ESP32-S3 Plus | GPIO | → | Wio-E5 mini / part | Why |
|---|---|---|---|---|
| `3V3` | — | → | `3V3` (module rail) | On battery the XIAO has no 5 V (wiki: "no voltage on the 5V pin"). |
| `GND` | — | → | `GND` | One ground wire is enough. |
| `D0` | GPIO1 | → | `RX` | UART TX to the E5. |
| `D1` | GPIO2 | ← | `TX` | UART RX from the E5. |
| `D3` | GPIO4 | ← | battery divider midpoint | ADC1 channel; ADC2 is unusable while Wi-Fi runs. |
| `BAT+` / `BAT−` pads | — | ← | LiPo cell | Charged by the XIAO when USB-C is plugged. |

Parts: R1 100 kΩ, R2 and R3 1 MΩ, C1 100 µF (≥ 6.3 V), C2 and C3 100 nF.

### Why these pins

- **Not D6/D7 (GPIO43/44), the "TX/RX" on the silkscreen.** GPIO43 is UART0
  TX, where the ESP32-S3 ROM prints its boot log at 115200 baud on *every*
  reset — including each deep-sleep wake, i.e. every 5 minutes. On D0/D1 the
  E5 never sees that.
- **D0/D1 (GPIO1/2) are RTC-domain GPIOs, not strapping pins** (the strapping
  pins are GPIO0, 3, 45, 46 — leave D2 = GPIO3 alone).
- **R1 pull-up on the E5's RX.** During deep sleep the ESP32's GPIO1 is no
  longer driven. A floating RX line can look like a start bit to the E5 and
  wake it from `AT+LOWPOWER` at random. 100 kΩ to 3V3 holds it at the UART
  idle level (high); the 3V3 rail stays on in deep sleep.
- **Battery divider on D3, not the Plus's `ADC_BAT` (GPIO10).** The Plus wiki
  lists `ADC_BAT` on GPIO10, but the same wiki also says there is no battery
  GPIO, and a Seeed forum thread found no on-board divider. **Checked
  2026-11-28: GPIO10 floats** (raw ADC 198…59875 over 64 reads with a LiPo
  connected), so there is no on-board divider and D3 it is. 2 × 1 MΩ draws
  ~2 µA from the cell; C3 gives the ADC a low-impedance source for the
  sample. Calibrate the ratio once against a voltmeter: on this board
  3.715 V read as 1.828 V at GPIO4, so `LORA_BATTERY_DIVIDER = "2.032"`
  instead of the nominal 2.0 (which read 1.6 % low).

## Powering the E5 from 3.3 V

The Wio-E5 mini wiki rates the board's supply input at **3.7–5 V** — that is
the input of its own regulator (the `5V`/`VIN` header pin and the USB-C). A
LiPo falls below 3.7 V long before it is empty, and the XIAO has no 5 V on
battery, so we feed the **module's 3.3 V rail directly** from the XIAO's 3V3
and bypass the E5 board's regulator. The STM32WLE5 itself runs from 3.3 V;
the original Pico build powered it the same way before it moved to 5 V.

> ### Identify the E5's 3.3 V pin before wiring
>
> The Wio-E5 mini breaks out both its regulator input and its 3.3 V rail, and
> the wiki does not list the header labels. Measure instead of trusting a
> silkscreen guess:
>
> 1. Power the E5 alone from its own USB-C (nothing else connected).
> 2. Meter between `GND` and each candidate supply pin.
>    - **~5 V** → regulator input. **Leave it unconnected.**
>    - **~3.3 V** → the module rail. This one goes to the XIAO's `3V3`.
> 3. Unplug the E5's USB-C before connecting it to the XIAO, and never plug
>    both USB ports while the boards are wired: the E5's USB-C drives the same
>    UART lines through its USB-to-UART bridge.

C1/C2 sit at the E5's 3V3 pin: the radio draws its transmit burst from the
XIAO's regulator through the jumper wires. The Seeed wiki says the XIAO's 3V3
pin can supply up to 700 mA (a generic statement for the series, not checked
for the Plus).

Fallback if the 3.3 V rail can't be identified: feed `BAT+` to the E5's
`5V`/`VIN` pin instead. That keeps the E5's regulator in the path and works
while the cell is above ~3.7 V, but the E5 may brown out as the battery
drains — the uplinks stop before the XIAO does.

## Current budget (estimates, not measured)

| Load | Draw |
|---|---|
| ESP32-S3 deep sleep (XIAO ESP32-S3 Plus wiki, 3.8 V) | 33.5 µA |
| Wio-E5 module in `AT+LOWPOWER` | µA range (module "as low as 2.1 µA") |
| Battery divider R2+R3 | ~2 µA |
| ESP32-S3 awake, Wi-Fi off | tens of mA |
| ESP32-S3 with Wi-Fi, peaks | ~300–500 mA (brief) |
| E5 transmit burst | 26 mA at 14 dBm, the EU868 maximum (module datasheet V1.1; 111–118 mA is the 915/470 MHz part at 22 dBm) |
| Wio-E5 module supply range | 1.8–3.6 V recommended, 3.9 V absolute max (datasheet V1.1, tables 2–3) |

Measured on USB power (2026-11-24): see
[the bring-up log](bringup-esp32s3.md#current-measurements-2026-11-24-usb-power-no-battery).

Measure on the battery lead with USB-C **unplugged**: while USB is connected
to a computer, CircuitPython only simulates deep sleep.

## Wio-E5 mini — UART defaults (AT command mode)

| Parameter | Value |
|---|---|
| Baud rate | 9600 |
| Data bits | 8 |
| Parity | None |
| Stop bits | 1 |
| Flow control | None |

These are the factory defaults. The bootloader at 115200 only runs when the
BOOT button (PB13) is held at reset — not our case. Both boards are 3.3 V
logic: **no level shifter**. The E5 has no enable pin; its UART is live at
power-up.

## XIAO ESP32-S3 Plus — pin map (Seeed wiki)

| Pin | GPIO | Notes |
|---|---|---|
| D0 | GPIO1 | **E5 UART TX** |
| D1 | GPIO2 | **E5 UART RX** |
| D2 | GPIO3 | strapping pin (JTAG source) — avoid |
| D3 | GPIO4 | **battery sense** (ADC1) |
| D4 / D5 | GPIO5 / GPIO6 | I²C SDA / SCL — free for an ambient sensor |
| D6 / D7 | GPIO43 / GPIO44 | UART0 TX/RX — ROM boot log, avoid for the E5 |
| D8 / D9 / D10 | GPIO7 / 8 / 9 | SPI |
| D11–D15 | GPIO38–42 | Plus only; GPIO39–42 are also JTAG |
| D16 | GPIO10 | Plus only; listed as `ADC_BAT` (unverified) |
| D17 / D18 / D19 | GPIO13 / 12 / 11 | Plus only |
| — | GPIO21 | user LED |
| BOOT button | GPIO0 | strapping pin |

CircuitPython 10.3.2 runs the `seeed_xiao_esp32_s3_sense` build on the Plus.
The Plus-only `board.D11`–`D19` names were added after 10.3.2 (PR #10701), so
the code uses `microcontroller.pin.GPIO*` names throughout.

## Legacy: Raspberry Pi Pico 2 W

The first version of this node ran on a Pico 2 W, which CircuitPython 10.3.2
supports without an `alarm` module (no deep sleep, ~30 mA measured with Wi-Fi
off). `src/board_hw.py` still selects these pins when it sees
`raspberry_pi_pico2_w`:

| Pico 2 W pin | Physical | → | LoRa-E5 mini |
|---|---|---|---|
| `VBUS` (5 V from USB) | 40 | → | `5V` / `VIN` (regulator input) |
| `GND` | 38 | → | `GND` |
| `GP0` (UART0 TX) | 1 | → | `RX` |
| `GP1` (UART0 RX) | 2 | ← | `TX` |

There, the E5 was fed from the Pico's USB 5 V through its own regulator.
`VBUS` only carries 5 V while USB is plugged in; on battery, power both boards
through the Pico's `VSYS` (pin 39) and feed the E5's 3.3 V rail from
`3V3(OUT)` (pin 36), as above.
