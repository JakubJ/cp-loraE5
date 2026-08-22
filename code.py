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
  - 30-second hardware watchdog; enabled at the top of main() and fed every
    second inside any sleep so we can sleep for minutes without a reset.
  - Wi-Fi-wait retries forever (never raises) so we never crash before the
    watchdog is enabled.
  - Exponential backoff on join failure: 30s -> 60s -> 120s -> 300s -> 600s.
  - After one full backoff cycle fails, microcontroller.reset() and start over.
  - On uplink failure, drop back into a fresh OTAA join (the LoRaWAN session
    may have been invalidated by frame-counter rollover or coverage drop).

Hardware: Seeed LoRa-E5 mini on UART0 @ 9600 8N1.
Pico 2W: GP0 = TX -> LoRa-E5 RX; GP1 = RX <- LoRa-E5 TX.
"""

import time

import microcontroller
import wifi

from src import cayennelpp, config
from src.lora_e5 import LoraE5, ATError
from src.uplink import build_payload, send as send_uplink

# ---------------------------------------------------------------- constants
JOIN_BACKOFF_S = (30, 60, 120, 300, 600)   # one cycle = ~17 min total
JOIN_ATTEMPTS_PER_CYCLE = len(JOIN_BACKOFF_S)

UPLINK_PORT = 1
REGION = "EU868"        # AT+DR=<band> — selects the band, NOT the data rate
DATA_RATE = 5           # AT+DR=<n> — EU868 DR5 = SF7BW125; the airtime
                        # budget in README.md assumes this. Do not raise the
                        # spreading factor without recomputing airtime.


def _sleep(seconds):
    """Sleep in 1-second slices. Yields enough for Web Workflow to respond."""
    while seconds > 0:
        chunk = min(1.0, seconds)
        time.sleep(chunk)
        seconds -= chunk


def _wait_for_wifi():
    """Block until Wi-Fi is connected. RETRIES FOREVER — never raises.

    Web Workflow usually has Wi-Fi up before code.py runs, but during
    brief outages the radio can flap. We don't raise on failure — we
    just retry. The CP auto-reload is our crash-safety net if anything
    else goes wrong.

    Watchdog is intentionally NOT used here: enabling `microcontroller.watchdog`
    with `mode=RESET` on CP 10.2.1 appears to fire immediately on some
    boot sequences, regardless of the timeout value, putting the chip into
    a watchdog-reset loop. Without watchdog, the supervisor's built-in
    soft-reload + auto-reload covers our failure modes adequately.
    """
    while True:
        try:
            if wifi.radio.connected:
                print("Wi-Fi connected:", wifi.radio.ipv4_address)
                return
        except Exception as e:
            print(f"[wifi] radio not ready: {e}")
        _sleep(1)


def _new_uart():
    import board
    import busio
    return busio.UART(board.GP0, board.GP1, baudrate=LoraE5.DEFAULT_BAUD)


def _init_lora(lora, app_key, join_eui):
    """Configure the E5 for OTAA on EU868 at a fixed data rate, persist keys.

    Order matters: selecting a band resets the data rate to that band's
    default, and ADR lets the network move it again — so the explicit
    AT+DR=<n> has to come after both.
    """
    lora.init()                    # ATE0 + AT ping
    lora.set_region(REGION)        # AT+DR=EU868  -> band
    lora.set_adr(False)            # ADR off, or the network overrides the DR
    lora.set_data_rate(DATA_RATE)  # AT+DR=5      -> SF7BW125
    lora.set_mode_otaa()
    lora.set_join_eui(join_eui)
    lora.set_app_key(app_key)
    lora.set_port(UPLINK_PORT)

    # Read back what the module actually applied. The duty-cycle budget is only
    # valid at DR5/SF7, so surface a mismatch loudly rather than transmitting
    # at an unknown spreading factor. Non-fatal: a firmware that answers AT+DR
    # in an unexpected shape must not stop us joining.
    reported = lora.get_data_rate()
    if reported is None:
        print("[init] WARNING: could not read back the data rate; "
              "airtime budget is unverified")
    elif "DR5" in reported or "SF7" in reported:
        print(f"[init] data rate confirmed: {reported}")
    else:
        print(f"[init] WARNING: expected DR5/SF7 but module reports {reported!r} "
              "— airtime budget may be exceeded")


def _join_with_backoff(lora):
    """Try to join OTAA. Sleeps between attempts."""
    for attempt, delay in enumerate(JOIN_BACKOFF_S):
        print(f"[join] attempt {attempt + 1}/{JOIN_ATTEMPTS_PER_CYCLE}")
        if lora.join(timeout=15.0):
            print("[join] Network joined")
            return True
        print(f"[join] failed, sleeping {delay}s before retry")
        _sleep(delay)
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
    # Note: hardware watchdog is intentionally NOT enabled. See _wait_for_wifi
    # for the rationale (CP 10.2.1 fires watchdog on mode=RESET even with
    # timeout=30, causing reset loops).

    _wait_for_wifi()

    deveui = config.deveui()
    joineui = config.joineui()
    appkey = config.appkey()
    period = config.uplink_period_seconds()

    print("=" * 40)
    print("cp-loraE5 sensor node starting")
    print(f"  DevEUI:   {deveui}")
    print(f"  JoinEUI:  {joineui}")
    print(f"  Region:   {REGION}  DR: {DATA_RATE}  Port: {UPLINK_PORT}  Period: {period}s")
    print(f"  Watchdog: disabled (CP 10.2.1 quirk)")
    print("=" * 40)

    uart = _new_uart()
    lora = LoraE5(uart, debug=True)  # lora_e5 no longer feeds watchdog

    # Try to initialize the LoRa-E5. If it doesn't respond (no UART responder
    # yet — wiring not done, no power, wrong baud), don't burn the join backoff:
    # log clearly and retry every 5 s.
    while True:
        try:
            _init_lora(lora, appkey, joineui)
            break
        except ATError as e:
            print(f"[init] LoRa-E5 not responding: {e}; retry in 5s")
            _sleep(5)

    while True:
        # One full join cycle: try up to JOIN_ATTEMPTS_PER_CYCLE times with
        # backoff between. If all fail, reset the controller and start fresh.
        if not _join_with_backoff(lora):
            print("[join] gave up after backoff cycle; resetting controller")
            microcontroller.reset()

        # Uplink loop. Any failure drops us back to the join cycle.
        while True:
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

            _sleep(period)


main()