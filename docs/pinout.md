# Pinout, power & UART defaults

## Power topology

One USB cable, plugged into the **Pico 2W**. The Pico passes the raw 5 V USB
rail out on `VBUS` to the LoRa-E5 mini, and each board runs its own regulator
for its own 3.3 V demand.

```
   USB 5 V ──► Pico 2W ──► onboard buck-boost ──► Pico 3.3 V logic
                  │
                  └── VBUS (pin 40) ──► LoRa-E5 mini ──► onboard LDO ──► E5 3.3 V
```

This keeps the E5's transmit current (~110 mA at +22 dBm) off the Pico's
regulator, which previously had to supply it through `3V3(OUT)`.

### Why the cable goes into the Pico, not the E5

- **The E5's USB-C shares this UART.** The STM32WLE5 has no native USB, so the
  mini board's USB-C runs through a USB-to-UART bridge wired to the same module
  UART pins broken out on the header. Powering that port puts a second driver on
  the E5's RX line, competing with `GP0`.
- **The Pico's USB is the recovery path.** BOOTSEL reflashing and safe mode both
  need it — and since `boot.py` calls `storage.disable_usb_drive()`, safe mode is
  the only way to get the `CIRCUITPY` drive back.

**Never plug both USB ports at once.** With `VBUS` tied to the E5's regulator
input, a second cable ties two host 5 V rails together and energises the bridge
chip on your UART.

## Pico 2W ↔ LoRa-E5 mini

```
   Pico 2W                                   LoRa-E5 mini
   ────────                                  ────────────
   pin 40  VBUS (5 V from USB) ───────────►  5V / VIN   (regulator INPUT)
   pin 38  GND                 ───────────►  GND
   pin 1   GP0 (UART0 TX)      ───────────►  RX
   pin 2   GP1 (UART0 RX)      ◄───────────  TX
```

| Pico 2W | Physical pin | → | LoRa-E5 mini |
|---|---|---|---|
| `VBUS` | 40 | → | `5V` / `VIN` (regulator input) |
| `GND` | 38 | → | `GND` |
| `GP0` (UART0 TX) | 1 | → | `RX` |
| `GP1` (UART0 RX) | 2 | ← | `TX` |

Cross TX↔RX. Both sides are 3.3 V logic — **no level shifter required**, and
that stays true regardless of which rail feeds the E5's regulator. The E5 has no
EN pin to drive; UART is live at reset.

Only one ground wire is needed; all Pico `GND` pins are common. Pin 38 is chosen
because it sits next to `VBUS`, so power is one adjacent pair and the UART is
another (pins 1/2).

> ### Verify the E5 supply pin before applying 5 V
>
> The LoRa-E5 mini breaks out both a regulator input **and** the module's 3.3 V
> rail. Feeding 5 V into the 3.3 V pin puts 5 V directly on the STM32WLE5's
> supply and destroys it. The exact silkscreen label varies, so measure rather
> than trusting a label:
>
> 1. Power the E5 alone from its own USB-C.
> 2. Meter between `GND` and the candidate pin.
>    - **~5 V** → regulator input. Wire this to `VBUS`.
>    - **~3.3 V** → downstream of the LDO. **Do not put 5 V here.**
> 3. If only the 3.3 V rail is exposed, revert to the old arrangement: feed it
>    from the Pico's `3V3(OUT)` (pin 36) and leave `VBUS` unconnected.

## Pico 2W — power pins

| Pin | Name | Notes |
|---|---|---|
| 40 | `VBUS` | Raw USB 5 V. Present only while USB is connected. Used here to feed the E5. |
| 39 | `VSYS` | Main system input, 1.8–5.5 V. Fed from `VBUS` through an onboard Schottky. |
| 36 | `3V3(OUT)` | Output of the Pico's regulator. **No longer used for the E5.** |
| 37 | `3V3_EN` | Pull low to disable the Pico's regulator. |
| 3, 8, 13, 18, 23, 28, 33, 38 | `GND` | All common. |

If you later want battery operation, power the pair through `VSYS` (pin 39)
instead — the Schottky stops it back-feeding the USB connector. Do **not** drive
5 V into `VBUS` from an external supply; that pushes current back at the USB
port.

### Current budget

| Load | Draw |
|---|---|
| LoRa-E5, +22 dBm TX | ~110 mA (brief) |
| LoRa-E5, RX / idle | ~6 mA |
| Pico 2W, Wi-Fi associated | ~50 mA, higher on bursts |
| **Peak total** | **~200 mA** — inside a 500 mA USB 2.0 port |

## LoRa-E5 mini — UART defaults (AT command mode)

| Parameter | Value |
|---|---|
| Baud rate | 9600 |
| Data bits | 8 |
| Parity | None |
| Stop bits | 1 |
| Flow control | None |

These are the factory defaults out of the box; the bootloader at 115200
only applies when the BOOT pin is held LOW at reset — not our case.

## Pico 2W — UART0 pin map

| GP# | Physical pin | Function |
|---|---|---|
| GP0 | 1 | UART0 TX |
| GP1 | 2 | UART0 RX |
| GP2 | 4 | UART0 CTS (unused) |
| GP3 | 5 | UART0 RTS (unused) |

We use `busio.UART(board.GP0, board.GP1, baudrate=9600)` in `src/lora_e5.py`.

## Optional — exposing a status LED

If you want a heartbeat LED, GP25 is the on-board LED on the Pico W / 2W.
Not wired into this project today; reserved for future use.
