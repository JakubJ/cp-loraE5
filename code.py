"""Standalone LoRaWAN sensor node — entrypoint.

Every LORA_UPLINK_PERIOD_SECONDS (default 5 min) reads the chip temperature
and the battery voltage and uplinks them as Cayenne LPP over a Seeed LoRa-E5
mini to The Things Network v3 (OTAA, EU868 SF7).

Hardware: Seeed XIAO ESP32-S3 Plus (the original Raspberry Pi Pico 2 W still
works). Everything board-specific — UART pins, battery sense, deep-sleep
support — is in src/board_hw.py; this file is board-agnostic.

Wi-Fi: when settings.toml has CIRCUITPY_WIFI_SSID, the CircuitPython
firmware connects before code.py runs (and starts the Web Workflow), so we
only wait for it. Otherwise code.py connects itself with LORA_WIFI_SSID /
LORA_WIFI_PASSWORD when it needs Wi-Fi (cold-boot window, maintenance).

Power (LORA_POWER_MODE in settings.toml, see src/config.py):
  - In every mode the LoRa-E5 is put to sleep (AT+LOWPOWER) after each
    uplink; it keeps its LoRaWAN session and wakes on the next UART byte.
  - always_on (default): Wi-Fi and Web Workflow stay up all the time.
  - wifi_window: Wi-Fi stays up for WIFI_SERVICE_WINDOW_S after a cold boot
    (time to deploy or watch), then is switched off.
  - deep_sleep: same service window, then the board deep-sleeps between
    uplinks. Every wake restarts code.py; because the E5 stays powered and
    still holds the session, a wake skips init and join and goes straight to
    the uplink. Only a cold boot (or a lost session) joins. Builds without
    the `alarm` module (CircuitPython 10.3.2 for the Pico 2 W) fall back to
    wifi_window with a warning at boot.

Maintenance window (wifi_window / deep_sleep): a TTN downlink on FPort
MAINT_PORT reopens Wi-Fi for N minutes, N = first payload byte (empty
payload = MAINT_DEFAULT_MIN, 0 = close now, capped at MAINT_MAX_MIN). Class A:
it is delivered in the RX window after the next uplink, so it takes effect
within one period. No power-cycle and no join needed. In deep_sleep with
LORA_WIFI_* (no CIRCUITPY_WIFI_SSID, hence no Web Workflow from code.py's
own connection), the window brings the Web Workflow up anyway: boot.py
switches settings.toml to CIRCUITPY_WIFI_* for the window and back after
it, across 1-s deep sleeps (src/websettings.py, src/web_switch.py).

Resilience:
  - No hardware watchdog. On CircuitPython 10.2.1 (Pico 2 W),
    microcontroller.watchdog with mode=RESET could fire immediately during
    some boot sequences regardless of the configured timeout, producing a
    reset loop. Not yet re-tested on the ESP32-S3.
  - Wi-Fi-wait retries forever in always_on (never raises) rather than
    crashing on a brief radio flap; the power-saving modes give up after
    WIFI_WAIT_S so a missing AP can't stop the uplinks.
  - Exponential backoff on join failure: 30s -> 60s -> 120s -> 300s -> 600s.
  - After one full backoff cycle fails, microcontroller.reset() and start over.
  - On uplink failure, drop back into a fresh OTAA join (the LoRaWAN session
    may have been invalidated by frame-counter rollover or coverage drop).
"""

import time

import microcontroller
import wifi

from src import board_hw, config, schedule, web_switch
from src import websettings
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

MAINT_PORT = 10              # downlink FPort that opens a maintenance window
MAINT_DEFAULT_MIN = 10       # window length for an empty payload
MAINT_MAX_MIN = 60

_NS = 1_000_000_000


def _sleep(seconds):
    """Sleep in 1-second slices. Yields enough for Web Workflow to respond."""
    while seconds > 0:
        chunk = min(1.0, seconds)
        time.sleep(chunk)
        seconds -= chunk


# --------------------------------------------------------------------- Wi-Fi
def _wait_for_wifi(timeout=None):
    """Wait for the firmware's own connection. Returns True once connected.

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


def _wifi_on():
    """Bring Wi-Fi up from code (after _wifi_off(), or without CIRCUITPY_WIFI_SSID).

    Returns True when connected. Never raises: Wi-Fi is for maintenance, it
    must not stop the uplinks.
    """
    try:
        if not wifi.radio.enabled:
            wifi.radio.enabled = True
        if wifi.radio.connected:
            return True
        ssid, password = config.wifi_credentials()
        if ssid is None:
            print("[wifi] no SSID in settings.toml; staying offline")
            return False
        wifi.radio.connect(ssid, password, timeout=WIFI_WAIT_S)
        print("Wi-Fi connected:", wifi.radio.ipv4_address)
        return True
    except Exception as e:
        print(f"[wifi] connect failed: {type(e).__name__}: {e}")
        return False


def _bring_up_wifi(mode):
    """Cold boot: get Wi-Fi up, the firmware's way if it manages it."""
    if config.firmware_wifi():
        if _wait_for_wifi(None if mode == "always_on" else WIFI_WAIT_S):
            return
    if mode == "always_on":
        while not _wifi_on():
            _sleep(5)
    else:
        _wifi_on()


def _wifi_off():
    """Switch the radio off. Web Workflow is gone until Wi-Fi comes back."""
    try:
        wifi.radio.enabled = False
        print("[power] Wi-Fi off")
    except Exception as e:
        print(f"[power] could not switch Wi-Fi off: {e}")


# --------------------------------------------------------------- deep sleep
def _woke_from_deep_sleep():
    """True if this run of code.py is a wake from our own deep-sleep alarm."""
    try:
        import alarm
        return isinstance(alarm.wake_alarm, alarm.time.TimeAlarm)
    except (ImportError, AttributeError):
        return False


def _reloaded():
    """True if code.py was restarted by a reload (auto-reload after an
    upload, Ctrl-D, supervisor.reload()) rather than by a reset or wake."""
    try:
        import supervisor
        reasons = [getattr(supervisor.RunReason, n, None) for n in
                   ("AUTO_RELOAD", "SUPERVISOR_RELOAD", "REPL_RELOAD")]
        return supervisor.runtime.run_reason in reasons
    except Exception:
        return False


def _stored_slot():
    """RTC time of the slot the last deep sleep was aimed at, or None."""
    try:
        import alarm
        return schedule.unpack(alarm.sleep_memory[0:schedule.SIZE])
    except Exception:
        return None


def _deep_sleep(seconds, slot_ms=None):
    """Deep-sleep the board; code.py starts over when the alarm fires.

    `slot_ms` is the RTC time (time.time() * 1000, an int) the wake is aimed
    at; it is kept in alarm.sleep_memory so the wake can stay on the grid
    (src/schedule.py). Without one, it is now + seconds. Never compute it
    in floats: they are single precision on CircuitPython.

    While USB is connected to a host — or a Web Workflow REPL is attached —
    CircuitPython only simulates deep sleep (same behaviour, no power saving).

    Returns (instead of sleeping) when the build has no `alarm` module:
    CircuitPython 10.3.2 for the Pico 2 W ships without it. The caller then
    waits with time.sleep, i.e. behaves like wifi_window.
    """
    if not board_hw.has_alarm():
        return
    import alarm
    try:
        if slot_ms is None:
            slot_ms = time.time() * 1000 + int(seconds * 1000)
        alarm.sleep_memory[0:schedule.SIZE] = schedule.pack(slot_ms)
    except Exception as e:   # no RTC / sleep_memory: the wake falls back
        print(f"[power] could not store the wake slot: {e}")
    if config.web_switched():
        # The board switched settings.toml to CIRCUITPY_WIFI_* for a window
        # that is over now: boot.py switches it back at the wake. Asked
        # before every sleep until it's done (a sleep with a REPL attached is
        # only simulated and doesn't run boot.py).
        try:
            web_switch.request(websettings.CMD_DISABLE)
            print("[web] switching back to LORA_WIFI_* at the wake")
        except Exception as e:
            print(f"[web] could not request the switch back: {e}")
    print(f"[power] deep sleep {seconds:.1f}s")
    wake = alarm.time.TimeAlarm(monotonic_time=time.monotonic() + seconds)
    alarm.exit_and_deep_sleep_until_alarms(wake)


# --------------------------------------------------------------------- LoRa
def _new_lora():
    return LoraE5(board_hw.new_uart(LoraE5.DEFAULT_BAUD), debug=True)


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
    """Chip temperature (°C) and battery voltage (V); either may be None.

    The chip temperature is the die, not the air — closer to ambient when
    the board deep-sleeps between readings than when it idles awake.
    """
    temp = microcontroller.cpu.temperature
    return (None if temp is None else float(temp)), board_hw.battery_voltage()


def _uplink_once(lora):
    """Measure and send one uplink, then put the E5 to sleep.

    Returns True on success, False if the caller should rejoin.
    """
    try:
        temp_c, volts = _read_sensor()
        payload = build_payload(temp_c, volts)
        t_text = f"{temp_c:.1f}C" if temp_c is not None else "n/a"
        v_text = f"{volts:.2f}V" if volts is not None else "n/a"
        print(f"[uplink] temp={t_text} vbat={v_text} -> {payload}")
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


def _maintenance_minutes(lora, mode):
    """Minutes requested by a maintenance downlink after the last uplink, or None."""
    dl = lora.take_downlink()
    if dl is None:
        return None
    port, data = dl
    if port != MAINT_PORT:
        print(f"[downlink] port {port} has no handler; ignored")
        return None
    if mode == "always_on":
        print("[maint] Wi-Fi is always on in this mode; downlink ignored")
        return None
    return min(data[0], MAINT_MAX_MIN) if data else MAINT_DEFAULT_MIN


def _request_web_window(minutes):
    """deep_sleep with LORA_WIFI_*: Wi-Fi from code.py brings no Web Workflow
    (it needs CIRCUITPY_WIFI_SSID at boot), so have boot.py switch the keys
    and wake in 1 s with the Web Workflow up (src/websettings.py). Returns
    only if that isn't possible here; the caller then opens a plain window.
    """
    if not (board_hw.has_alarm() and config.web_switch_possible()):
        return
    try:
        web_switch.request(websettings.CMD_ENABLE, minutes)
    except Exception as e:
        print(f"[web] could not request the Web Workflow: {e}")
        return
    print(f"[web] Web Workflow for {minutes} min: switching to "
          "CIRCUITPY_WIFI_* at the wake")
    _deep_sleep(1)


def _apply_maintenance(minutes, window_ends, mode):
    """Open (minutes > 0) or close (0) the Wi-Fi window. Returns the new end."""
    if minutes is None:
        return window_ends
    if minutes == 0:
        print("[maint] window closed by downlink")
        return time.monotonic()      # expires at the check right after this
    if mode == "deep_sleep":
        _request_web_window(minutes)     # returns only if it can't
    print(f"[maint] Wi-Fi window open for {minutes} min")
    _wifi_on()
    return time.monotonic() + minutes * 60


def _web_window(period, minutes, first_uplink_s):
    """Stay awake with the Web Workflow up for `minutes`, uplinking on
    schedule in the existing session (no join); never returns. At the end
    the loop deep-sleeps, and _deep_sleep() asks boot.py to switch back."""
    print(f"[web] Web Workflow window: {minutes} min")
    _wait_for_wifi(WIFI_WAIT_S)
    lora = _new_lora()
    window_ends = time.monotonic() + minutes * 60
    _run(lora, "deep_sleep", period, window_ends,
         time.monotonic_ns() + first_uplink_s * _NS, joined=True)


# ---------------------------------------------------------------- main loop
def _uplink_loop(lora, mode, period, window_ends, next_ns):
    """Send on a fixed schedule until an uplink fails.

    Returns the open window's end time (or None) so the caller can rejoin and
    keep the window. The time spent sending (RX windows, E5 sleep/wake) comes
    out of the period instead of being added to it, which had stretched 300 s
    to ~312 s. Integer nanoseconds, because CircuitPython's float monotonic()
    loses resolution as uptime grows.
    """
    period_ns = period * _NS
    while True:
        left_ns = next_ns - time.monotonic_ns()
        if left_ns > 0:
            if mode == "deep_sleep" and window_ends is None:
                # left_ns is crystal time; the sleep runs on the RC clock
                left_ms = schedule.stretch_ms(left_ns // 1_000_000,
                                              config.sleep_clock_ppm())
                _deep_sleep(left_ms / 1000)
                # returns only without `alarm`
            _sleep(left_ns / _NS)
        else:
            next_ns = time.monotonic_ns()    # fell behind: fresh schedule
        next_ns += period_ns
        if not _uplink_once(lora):
            return window_ends
        window_ends = _apply_maintenance(_maintenance_minutes(lora, mode),
                                         window_ends, mode)
        if window_ends is not None and time.monotonic() >= window_ends:
            window_ends = None
            _wifi_off()


def _run(lora, mode, period, window_ends, next_ns, joined):
    """Join if needed, run the uplink loop, rejoin whenever it breaks out."""
    while True:
        if not joined:
            _join_or_reset(lora)
        joined = False
        window_ends = _uplink_loop(lora, mode, period, window_ends, next_ns)
        next_ns = time.monotonic_ns()


def _after_deep_sleep(period, appkey, joineui, started_ns):
    """Wake path of deep_sleep mode: uplink with the E5's existing session.

    If the firmware brought Wi-Fi up (CIRCUITPY_WIFI_SSID set), switch it off
    first. If the uplink fails (the E5 lost its session, e.g. it browned
    out), fall back to the full init + join and retry once. A maintenance
    downlink keeps the board awake with Wi-Fi on; otherwise sleep again.

    The next sleep ends at the next slot of the RTC grid (src/schedule.py),
    so the boot before code.py doesn't stretch the period. If the RTC can't
    be trusted, it falls back to the period minus this run's time, which
    leaves the boot (~5 s) added per cycle.
    """
    now_ms = time.time() * 1000      # ints only: floats are single precision
    slot_ms = _stored_slot()
    on_grid, late_ms = schedule.check_wake(now_ms, slot_ms)
    try:
        web = web_switch.take()
    except Exception as e:
        web = None
        print(f"[web] could not read the request: {e}")
    if web is not None and web[0] == websettings.CMD_ENABLED:
        # boot.py switched to CIRCUITPY_WIFI_*, the firmware has the Web
        # Workflow up. The uplink that carried the downlink went out ~10 s
        # ago, so the next one is due in about a period.
        _web_window(period, web[1] or MAINT_DEFAULT_MIN, period - 10)
    if web is not None:
        print(f"[web] request {web[0]} was not carried out by boot.py "
              "(see boot_out.txt)")
    _wifi_off()
    lora = _new_lora()
    sent = _uplink_once(lora)
    if not sent:
        _init_until_ok(lora, appkey, joineui)
        _join_or_reset(lora)
        sent = _uplink_once(lora)
    minutes = _maintenance_minutes(lora, "deep_sleep") if sent else None
    if minutes:
        window_ends = _apply_maintenance(minutes, None, "deep_sleep")
        _run(lora, "deep_sleep", period, window_ends,
             started_ns + period * _NS, joined=True)   # never returns
    if on_grid:
        step_ms = schedule.rtc_period_ms(period, config.sleep_clock_ppm())
        nxt_ms = schedule.next_slot(slot_ms, time.time() * 1000, step_ms)
        left_ms = nxt_ms - time.time() * 1000
        print(f"[power] woke {late_ms // 1000:+d}s after the slot; next slot "
              f"in {left_ms // 1000}s")
        _deep_sleep(left_ms / 1000, nxt_ms)
    else:
        print(f"[power] wake slot not usable (stored {slot_ms}, now {now_ms}); "
              "fixed sleep")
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

    if mode == "deep_sleep" and config.web_switched() and _reloaded():
        # A deploy (or Ctrl-D) during a Web Workflow window: the E5 was not
        # reset and still holds the session, so carry on without a join.
        # The window starts over; the first uplink waits a full period.
        _web_window(period, WIFI_SERVICE_WINDOW_S // 60, period)

    _bring_up_wifi(mode)
    deveui = config.deveui()
    hw = board_hw.profile()

    print("=" * 40)
    print("cp-loraE5 sensor node starting")
    print(f"  Board:    {hw['name']} ({hw['board_id']})")
    print(f"  UART:     TX {hw['uart_tx']}  RX {hw['uart_rx']}  "
          f"Battery: {hw['battery_pin'] or 'n/a'} (x{hw['battery_divider']})")
    print(f"  DevEUI:   {deveui}")
    print(f"  JoinEUI:  {joineui}")
    print(f"  Region:   {REGION}  DR: {DATA_RATE}  Port: {UPLINK_PORT}  Period: {period}s")
    print(f"  Power:    {mode}  (maintenance downlink: FPort {MAINT_PORT})")
    # Read at cold boot, with Wi-Fi up, so a bad value fails where it shows.
    print(f"  Sleep clock correction: {config.sleep_clock_ppm():+d} ppm "
          f"({config.sleep_clock_ppm_key()})")
    if mode == "deep_sleep" and not board_hw.has_alarm():
        print("  WARNING:  this build has no `alarm` module; deep_sleep "
              "falls back to wifi_window (Wi-Fi off, no deep sleep)")
    if mode == "deep_sleep" and config.firmware_wifi():
        print("  NOTE:     CIRCUITPY_WIFI_SSID is set, so the firmware joins "
              "Wi-Fi on every wake; see README, Power")
    print("  Watchdog: disabled (see module docstring)")
    print("=" * 40)

    lora = _new_lora()
    _init_until_ok(lora, appkey, joineui)

    # Cold boot: in the power-saving modes Wi-Fi stays up for a service window
    # (deploy, watch.py) before it is switched off.
    window_ends = None
    if mode != "always_on":
        window_ends = time.monotonic() + WIFI_SERVICE_WINDOW_S
        print(f"[power] Wi-Fi service window: {WIFI_SERVICE_WINDOW_S}s")

    _run(lora, mode, period, window_ends, time.monotonic_ns(), joined=False)


main()
