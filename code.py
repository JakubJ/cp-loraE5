"""Standalone LoRaWAN sensor node — entrypoint.

Reads microcontroller.cpu.temperature every LORA_UPLINK_PERIOD_SECONDS
seconds (default 5 min) and uplinks it as Cayenne LPP over the Seeed LoRa-E5
mini to The Things Network v3 (OTAA, EU868 SF7).

We try to read cpu.voltage too; on RP2350 it currently returns None, so the
voltage channel is omitted from the payload when unavailable.

Wi-Fi is brought up by CircuitPython firmware from settings.toml before code.py
runs — we don't call wifi.radio.connect() here. The Web Workflow + WebSocket
REPL are reachable from boot.

Resilience:
  - 30-second watchdog; fed every second inside any sleep so we can sleep for
    minutes without triggering a reset.
  - Exponential backoff on join failure: 30s -> 60s -> 120s -> 300s -> 600s.
  - After one full backoff cycle fails, microcontroller.reset() and start over.
  - On uplink failure, drop back into a fresh OTAA join (the LoRaWAN session
    may have been invalidated by frame-counter rollover or coverage drop).

Hardware: Seeed LoRa-E5 mini on UART0 @ 9600 8N1.
Pico 2W: GP0 = TX -> LoRa-E5 RX; GP1 = RX <- LoRa-E5 TX.
"""

import time

import microcontroller
import watchdog
import wifi

from src import cayennelpp, config
from src.lora_e5 import LoraE5, ATError
from src.uplink import build_payload, send as send_uplink

# ---------------------------------------------------------------- constants
WATCHDOG_TIMEOUT_MS = 30_000
JOIN_BACKOFF_S = (30, 60, 120, 300, 600)   # one cycle = ~17 min total
JOIN_ATTEMPTS_PER_CYCLE = len(JOIN_BACKOFF_S)

UPLINK_PORT = 1
REGION = "EU868"        # set AT+DR=EU868 + AT+ADR=OFF for SF7-fixed duty cycle


def _sleep_with_watchdog(seconds, wd):
    """Sleep in 1-second slices, feeding the watchdog each slice.

    `time.sleep` is a blocking C call; the watchdog runs on a hardware timer
    that doesn't care about Python execution, so a long sleep will trigger the
    watchdog unless we feed it. Chunking into 1 s slices is the simplest fix.
    """
    while seconds > 0:
        wd.feed()
        chunk = min(1.0, seconds)
        time.sleep(chunk)
        seconds -= chunk


def _wait_for_wifi():
    """Belt-and-suspenders: Web Workflow usually has Wi-Fi up before code.py
    runs, but if for any reason it doesn't, give it 10 s."""
    for _ in range(20):
        try:
            if wifi.radio.connected:
                print("Wi-Fi connected:", wifi.radio.ipv4_address)
                return
        except Exception:
            pass
        time.sleep(0.5)
    raise RuntimeError("Wi-Fi never came up — check settings.toml")


def _new_uart():
    import board
    import busio
    return busio.UART(board.GP0, board.GP1, baudrate=LoraE5.DEFAULT_BAUD)


def _init_lora(lora, app_key, join_eui):
    """Configure the E5 for OTAA on EU868 SF7 and persist the keys."""
    lora.init()                  # ATE0 + AT ping
    lora.set_region(REGION)
    lora.set_adr(False)          # pin to SF7 for predictable duty cycle
    lora.set_mode_otaa()
    lora.set_join_eui(join_eui)
    lora.set_app_key(app_key)
    lora.set_port(UPLINK_PORT)


def _join_with_backoff(lora, wd):
    """Try to join OTAA. Sleeps with watchdog-feeding between attempts."""
    for attempt, delay in enumerate(JOIN_BACKOFF_S):
        wd.feed()
        print(f"[join] attempt {attempt + 1}/{JOIN_ATTEMPTS_PER_CYCLE}")
        if lora.join(timeout=15.0):
            print("[join] Network joined")
            return True
        print(f"[join] failed, sleeping {delay}s before retry")
        _sleep_with_watchdog(delay, wd)
    return False


def _read_sensor():
    """Read die temperature (°C) and supply voltage (V, or None if unavailable).

    RP2350 currently reports None for cpu.voltage; the Cayenne LPP encoder
    will omit the voltage channel in that case.
    """
    temp = microcontroller.cpu.temperature
    volts = microcontroller.cpu.voltage
    return float(temp), volts


def main():
    _wait_for_wifi()

    wd = watchdog.WatchDogTimer(timeout=WATCHDOG_TIMEOUT_MS)

    deveui = config.deveui()
    joineui = config.joineui()
    appkey = config.appkey()
    period = config.uplink_period_seconds()

    print("=" * 40)
    print("cp-loraE5 sensor node starting")
    print(f"  DevEUI:   {deveui}")
    print(f"  JoinEUI:  {joineui}")
    print(f"  Region:   {REGION}  Port: {UPLINK_PORT}  Period: {period}s")
    print(f"  Watchdog: {WATCHDOG_TIMEOUT_MS} ms")
    print("=" * 40)

    uart = _new_uart()
    lora = LoraE5(uart, debug=True, watchdog=wd)

    # Try to initialize the LoRa-E5. If it doesn't respond (no UART responder
    # yet — wiring not done, no power, wrong baud), don't burn the join backoff:
    # log clearly and retry every 5 s.
    while True:
        wd.feed()
        try:
            _init_lora(lora, appkey, joineui)
            break
        except ATError as e:
            print(f"[init] LoRa-E5 not responding: {e}; retry in 5s")
            _sleep_with_watchdog(5, wd)

    while True:
        # One full join cycle: try up to JOIN_ATTEMPTS_PER_CYCLE times with
        # backoff between. If all fail, reset the controller and start fresh.
        if not _join_with_backoff(lora, wd):
            print("[join] gave up after backoff cycle; resetting controller")
            wd.deinit()
            microcontroller.reset()

        # Uplink loop. Any failure drops us back to the join cycle.
        while True:
            wd.feed()
            try:
                temp_c, volts = _read_sensor()
                payload = build_payload(temp_c, volts)
                v_text = f"{volts:.2f}V" if volts is not None else "n/a"
                print(f"[uplink] temp={temp_c:.1f}C vbat={v_text} -> {payload}")
                if not send_uplink(lora, payload):
                    print("[uplink] send returned False; rejoin")
                    break
            except ATError as e:
                print(f"[uplink] AT error: {e}; rejoin")
                break
            except Exception as e:
                print(f"[uplink] unexpected {type(e).__name__}: {e}; rejoin")
                break

            _sleep_with_watchdog(period, wd)


main()
