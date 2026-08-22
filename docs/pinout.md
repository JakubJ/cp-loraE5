# Pinout & UART defaults

## Pico 2W � LoRa-E5 mini

```
   Pico 2W                          LoRa-E5 mini
   ────────                         ────────────
   GP0 (UART0 TX) ────────────────► RX
   GP1 (UART0 RX) ◄──────────────── TX
   GND            ────────────────► GND
   3V3(OUT)       ────────────────► VCC     (3.3–5 V tolerant)
```

Both sides are 3.3 V logic. **No level shifter required.**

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

| GP# | Function |
|---|---|
| GP0 | UART0 TX |
| GP1 | UART0 RX |
| GP2 | UART0 CTS (unused) |
| GP3 | UART0 RTS (unused) |

We use `busio.UART(board.GP0, board.GP1, baudrate=9600)` in `src/lora_e5.py`.

## Optional — exposing a status LED

If you want a heartbeat LED, GP25 is the on-board LED on the Pico W / 2W.
Not wired into this project today; reserved for future use.
