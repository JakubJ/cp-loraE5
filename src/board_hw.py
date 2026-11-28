"""Board-specific hardware: the UART to the LoRa-E5 and the battery sense.

Everything that differs between the supported boards lives here, keyed by
`board.board_id`, so code.py stays board-agnostic. settings.toml can
override every entry (LORA_UART_TX, LORA_UART_RX, LORA_BATTERY_PIN,
LORA_BATTERY_DIVIDER) — see src/config.py.

Pins are named as `microcontroller.pin` attributes (`GPIO1`), not `board`
aliases (`D0`): CircuitPython 10.3.2 has no Plus-specific board build, and
GPIO names work on every build of the same chip.

Supported boards:

- Seeed XIAO ESP32-S3 Plus (and the plain XIAO ESP32-S3). CircuitPython has
  one build for both, `seeed_xiao_esp32_s3_sense`.
  - UART on D0 = GPIO1 (TX -> E5 RX) and D1 = GPIO2 (RX <- E5 TX). Not
    D6/D7: GPIO43 is UART0 TX, where the ESP32-S3 ROM prints its boot log
    at 115200 baud on every reset — including every deep-sleep wake — which
    would land on the E5 as garbage.
  - Battery sense on D3 = GPIO4 (ADC1) through an external 1:2 divider
    (2 x 1 MOhm). The Plus wiki lists an `ADC_BAT` on GPIO10, but the
    on-board divider is unconfirmed, so we don't rely on it.
- Raspberry Pi Pico 2 W (the original hardware): UART0 on GP0/GP1, no
  battery sense, no `alarm` module (no deep sleep).
"""

import board
import microcontroller

from . import config

_XIAO_S3 = {
    "name": "Seeed XIAO ESP32-S3 (Plus)",
    "uart_tx": "GPIO1",
    "uart_rx": "GPIO2",
    "battery_pin": "GPIO4",
    "battery_divider": 2.0,
}

BOARDS = {
    "seeed_xiao_esp32_s3_sense": _XIAO_S3,
    "seeed_xiao_esp32s3": _XIAO_S3,
    "raspberry_pi_pico2_w": {
        "name": "Raspberry Pi Pico 2 W",
        "uart_tx": "GPIO0",
        "uart_rx": "GPIO1",
        "battery_pin": None,
        "battery_divider": 1.0,
    },
}

# A Li-ion/LiPo cell outside this range means the sense input is not wired
# (floating ADC) or the divider ratio is wrong. Report None rather than a
# made-up voltage.
_BATTERY_PLAUSIBLE_V = (2.5, 4.6)

_profile = None


def profile():
    """The pin profile for this board, with settings.toml overrides applied."""
    global _profile
    if _profile is not None:
        return _profile
    board_id = getattr(board, "board_id", "unknown")
    base = BOARDS.get(board_id)
    if base is None:
        base = {"name": board_id, "uart_tx": None, "uart_rx": None,
                "battery_pin": None, "battery_divider": 2.0}
    p = dict(base)
    p["board_id"] = board_id
    tx, rx = config.uart_pins()
    if tx:
        p["uart_tx"] = tx
    if rx:
        p["uart_rx"] = rx
    pin = config.battery_pin()
    if pin is not None:            # "" disables, a name overrides
        p["battery_pin"] = pin or None
    div = config.battery_divider()
    if div is not None:
        p["battery_divider"] = div
    if not p["uart_tx"] or not p["uart_rx"]:
        raise RuntimeError(
            f"unknown board {board_id!r}: set LORA_UART_TX and LORA_UART_RX "
            "(e.g. \"GPIO1\") in settings.toml"
        )
    _profile = p
    return p


def _pin(name):
    try:
        return getattr(microcontroller.pin, name)
    except AttributeError:
        raise RuntimeError(f"no pin {name!r} on this board (microcontroller.pin)")


# busio.UART's default timeout is 1 s, and every read() with nothing waiting
# blocks for all of it. LoraE5 polls with its own deadlines, so with the
# default each AT command took ~2 s (drain + the trailing-line wait) and a
# deep-sleep wake spent ~4 s of its 14 s awake in idle UART reads
# (measured 2026-11-27: AT 2028 ms -> 256 ms, wake() 2056 ms -> ~350 ms).
UART_TIMEOUT_S = 0.02


def new_uart(baudrate):
    """A busio.UART to the LoRa-E5 on this board's pins."""
    import busio
    p = profile()
    return busio.UART(_pin(p["uart_tx"]), _pin(p["uart_rx"]), baudrate=baudrate,
                      timeout=UART_TIMEOUT_S)


def battery_voltage(samples=16):
    """Battery voltage in volts, or None (no sense pin, or implausible value).

    Averages a few ADC reads and scales by the divider ratio. The ADC is
    released afterwards so the pin draws nothing between readings.
    """
    p = profile()
    if not p["battery_pin"]:
        return None
    import analogio
    adc = analogio.AnalogIn(_pin(p["battery_pin"]))
    try:
        total = 0
        for _ in range(samples):
            total += adc.value
        ref = adc.reference_voltage or 3.3
    finally:
        adc.deinit()
    volts = total / samples / 65535 * ref * p["battery_divider"]
    lo, hi = _BATTERY_PLAUSIBLE_V
    if not lo <= volts <= hi:
        print(f"[battery] {volts:.2f} V is implausible; check the divider "
              f"on {p['battery_pin']} (reported as n/a)")
        return None
    return volts


def has_alarm():
    """True if this CircuitPython build has the `alarm` module (deep sleep)."""
    try:
        import alarm  # noqa: F401
        return True
    except ImportError:
        return False
