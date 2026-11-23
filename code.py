"""Standalone LoRaWAN sensor node — entrypoint.

Reads microcontroller.cpu.temperature every LORA_UPLINK_PERIOD_SECONDS
seconds (default 5 min) and uplinks it as Cayenne LPP over the Seeed LoRa-E5
mini to The Things Network v3 (OTAA, EU868 SF7).

We try to read cpu.voltage too; on RP2350 it currently returns None, so the
voltage channel is omitted from the payload when unavailable.

Wi-Fi is brought up by CircuitPython firmware from settings.toml before code.py
runs — we don't call wifi.radio.connect() here. The Web Workflow + WebSocket
REPL are reachable from boot.

Power (LORA_POWER_MODE in settings.toml, see src/config.py):
  - In every mode the LoRa-E5 is put to sleep (AT+LOWPOWER) after each
    uplink; it keeps its LoRaWAN session and wakes on the next UART byte.
  - always_on (default): Wi-Fi and Web Workflow stay up all the time.
  - wifi_window: Wi-Fi stays up for WIFI_SERVICE_WINDOW_S after a cold boot
    (time to deploy or watch), then is switched off until the next
    power-cycle.
  - deep_sleep: same service window, then the Pico deep-sleeps between
    uplinks. Every wake restarts code.py; because the E5 stays powered and
    still holds the session, a wake skips init and join and goes straight to
    the uplink. Only a cold boot (or a lost session) joins. Builds without
    the `alarm` module (CircuitPython 10.3.2 for the Pico 2 W) fall back to
    wifi_window with a warning at boot.

Resilience:
  - No hardware watchdog. On CircuitPython 10.2.1, microcontroller.watchdog
    with mode=RESET can fire immediately during some boot sequences regardless
    of the configured timeout, producing a reset loop. The supervisor's
    built-in soft-reload and auto-reload cover our failure modes instead.
    Do not re-enable without testing on hardware.
  - Wi-Fi-wait retries forever in always_on (never raises) rather than
    crashing on a brief radio flap; the power-saving modes give up after
    WIFI_WAIT_S so a missing AP can't stop the uplinks.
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

WIFI_SERVICE_WINDOW_S = 600  # wifi_window / deep_sleep: Wi-Fi up after cold boot
WIFI_WAIT_S = 30             # power-saving modes: stop waiting for Wi-Fi after this


def _sleep(seconds):
    """Sleep in 1-second slices. Yields enough for Web Workflow to respond."""
    while seconds > 0:
        chunk = min(1.0, seconds)
        time.sleep(chunk)
        seconds -= chunk


def _wait_for_wifi(timeout=None):
    """Wait until Wi-Fi is connected. Returns True once it is.

    With timeout=None this RETRIES FOREVER and never raises: Web Workflow
    usually has Wi-Fi up before code.py runs, but during brief outages the
    radio can flap. With a timeout, returns False when it runs out.
    """
    deadline = None if timeout is None else time.monotonic() + timeout
    while True:
        try:
            if wifi.radio.connected:
                print("Wi-Fi connected:", wifi.radio.ipv4_address)
                return True
        except Exception as e:
            print(f"[wifi] radio not ready: {e}")
        if deadline is not None and time.monotonic() >= deadline:
            print(f"[wifi] not connected after {timeout}s; continuing without it")
            return False
        _sleep(1)


def _wifi_off():
    """Switch the radio off. Web Workflow is gone until the next power-cycle."""
    try:
        wifi.radio.enabled = False
        print("[power] Wi-Fi off")
    except Exception as e:
        print(f"[power] could not switch Wi-Fi off: {e}")


def _woke_from_deep_sleep():
    """True if this run of code.py is a wake from our own deep-sleep alarm."""
    try:
        import alarm
        return isinstance(alarm.wake_alarm, alarm.time.TimeAlarm)
    except (ImportError, AttributeError):
        return False


def _have_alarm():
    try:
        import alarm  # noqa: F401
        return True
    except ImportError:
        return False


def _deep_sleep(seconds):
    """Deep-sleep the Pico; code.py starts over when the alarm fires.

    While USB is connected to a host, CircuitPython only simulates deep sleep
    (the behaviour is the same, the power saving is not).

    Returns (instead of sleeping) when the build has no `alarm` module:
    CircuitPython 10.3.2 for the Pico 2 W ships without it. The caller then
    waits with time.sleep, i.e. behaves like wifi_window.
    """
    if not _have_alarm():
        return
    import alarm
    print(f"[power] deep sleep {seconds:.1f}s")
    wake = alarm.time.TimeAlarm(monotonic_time=time.monotonic() + seconds)
    alarm.exit_and_deep_sleep_until_alarms(wake)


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


def _init_until_ok(lora, app_key, join_eui):
    """Initialize the LoRa-E5, retrying every 5 s.

    If it doesn't respond (wiring not done, no power, wrong baud), don't burn
    the join backoff: log clearly and retry.
    """
    while True:
        try:
            _init_lora(lora, app_key, join_eui)
            return
        except ATError as e:
            print(f"[init] LoRa-E5 not responding: {e}; retry in 5s")
            _sleep(5)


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


def _join_or_reset(lora):
    """One full join cycle; if it fails, reset the controller and start fresh."""
    if not _join_with_backoff(lora):
        print("[join] gave up after backoff cycle; resetting controller")
        microcontroller.reset()


def _read_sensor():
    """Read die temperature (°C) and supply voltage (V, or None if unavailable).

    RP2350 currently reports None for cpu.voltage; the Cayenne LPP encoder
    will omit the voltage channel in that case.
    """
    temp = microcontroller.cpu.temperature
    volts = microcontroller.cpu.voltage
    return float(temp), volts


def _uplink_once(lora):
    """Measure and send one uplink, then put the E5 to sleep.

    Returns True on success, False if the caller should rejoin.
    """
    try:
        temp_c, volts = _read_sensor()
        payload = build_payload(temp_c, volts)
        v_text = f"{volts:.2f}V" if volts is not None else "n/a"
        print(f"[uplink] temp={temp_c:.1f}C vbat={v_text} -> {payload}")
        if not send_uplink(lora, payload):
            print("[uplink] send returned False; rejoin")
            return False
    except ATError as e:
        print(f"[uplink] AT error: {e}; rejoin")
        return False
    except Exception as e:
        print(f"[uplink] unexpected {type(e).__name__}: {e}; rejoin")
        return False
    lora.sleep()
    return True


def _after_deep_sleep(period, appkey, joineui, started_ns):
    """Wake path of deep_sleep mode: uplink with the E5's existing session.

    Wi-Fi came up again with the firmware's boot; switch it off first. If the
    uplink fails (the E5 lost its session, e.g. it browned out), fall back to
    the full init + join and retry once before sleeping again.

    The time this run took is subtracted from the next sleep, so the period
    stays at LORA_UPLINK_PERIOD_SECONDS. The boot before code.py (including
    the firmware's Wi-Fi reconnect) can't be measured here and still adds a
    few seconds per cycle.
    """
    _wifi_off()
    lora = LoraE5(_new_uart(), debug=True)
    if not _uplink_once(lora):
        _init_until_ok(lora, appkey, joineui)
        _join_or_reset(lora)
        _uplink_once(lora)
    elapsed_s = (time.monotonic_ns() - started_ns) / 1e9
    _deep_sleep(max(1, period - elapsed_s))


def main():
    started_ns = time.monotonic_ns()
    mode = config.power_mode()
    joineui = config.joineui()
    appkey = config.appkey()
    period = config.uplink_period_seconds()

    if mode == "deep_sleep" and _woke_from_deep_sleep():
        _after_deep_sleep(period, appkey, joineui, started_ns)
        return  # not reached: deep sleep restarts code.py

    _wait_for_wifi(None if mode == "always_on" else WIFI_WAIT_S)
    deveui = config.deveui()

    print("=" * 40)
    print("cp-loraE5 sensor node starting")
    print(f"  DevEUI:   {deveui}")
    print(f"  JoinEUI:  {joineui}")
    print(f"  Region:   {REGION}  DR: {DATA_RATE}  Port: {UPLINK_PORT}  Period: {period}s")
    print(f"  Power:    {mode}")
    if mode == "deep_sleep" and not _have_alarm():
        print("  WARNING:  this build has no `alarm` module; deep_sleep "
              "falls back to wifi_window (Wi-Fi off, no deep sleep)")
    print("  Watchdog: disabled (see module docstring)")
    print("=" * 40)

    lora = LoraE5(_new_uart(), debug=True)
    _init_until_ok(lora, appkey, joineui)

    # Cold boot: in the power-saving modes Wi-Fi stays up for a service window
    # (deploy, watch.py) before it is switched off.
    window_ends = None
    if mode != "always_on":
        window_ends = time.monotonic() + WIFI_SERVICE_WINDOW_S
        print(f"[power] Wi-Fi service window: {WIFI_SERVICE_WINDOW_S}s")

    while True:
        _join_or_reset(lora)

        # Uplink loop. Any failure drops us back to the join cycle.
        # Uplinks run on a fixed schedule: the time spent sending (RX windows,
        # E5 sleep/wake) comes out of the period instead of being added to it,
        # which had stretched 300 s to ~312 s. Integer nanoseconds, because
        # CircuitPython's float monotonic() loses resolution as uptime grows.
        next_ns = time.monotonic_ns()
        while True:
            next_ns += period * 1_000_000_000
            if not _uplink_once(lora):
                break
            if window_ends is not None and time.monotonic() >= window_ends:
                window_ends = None
                _wifi_off()
            left_ns = next_ns - time.monotonic_ns()
            if left_ns < 0:
                # Fell behind (e.g. a slow send): start a fresh schedule.
                next_ns = time.monotonic_ns()
                left_ns = 0
            if mode == "deep_sleep" and window_ends is None:
                _deep_sleep(max(1, left_ns / 1e9))
            _sleep(left_ns / 1e9)


main()
