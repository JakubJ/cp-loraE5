"""Uplink slots across deep sleep — pure functions, host-testable.

time.monotonic() starts over at every deep-sleep wake, so a fixed sleep of
"period minus the time code.py was awake" still adds the boot before
code.py (firmware start, Wi-Fi association) to every cycle.

Instead, deep_sleep keeps an absolute grid. Before sleeping, the board
stores the RTC time (time.time()) of the slot it will wake at in
alarm.sleep_memory; each wake sleeps until the slot after that one. That
works only if the RTC keeps running through deep sleep (ESP-IDF keeps
system time in the RTC domain — verified on the XIAO ESP32-S3 Plus,
2026-11-25). A wake that is far from its stored slot means the RTC did not
survive, or the memory is stale: check_wake() then says so and the caller
falls back to the fixed sleep.

The RTC and the wake alarm both run from the ESP32-S3's RC oscillator
during deep sleep, which is off by about a percent (12760 ppm fast on the
first board: a "300 s" grid gave 296.2 s between uplinks). The board can't
see that error, so rtc_period() stretches the grid by a measured ppm.

No hardware imports — keep it that way.
"""

MAGIC = 0xA6
SIZE = 7            # MAGIC + 6-byte big-endian slot in milliseconds

# How far from its slot a wake may be (code.py start minus slot, seconds)
# for the grid to be trusted. Normal: ~+5..10 s (boot, Wi-Fi association).
MAX_EARLY_S = 10
MAX_LATE_S = 120


def pack(slot):
    """Bytes to store in alarm.sleep_memory for an RTC slot (seconds)."""
    return bytes((MAGIC,)) + int(slot * 1000 + 0.5).to_bytes(6, "big")


def unpack(buf):
    """The stored slot in seconds, or None if the memory doesn't hold one."""
    if buf is None or len(buf) < SIZE or buf[0] != MAGIC:
        return None
    return int.from_bytes(bytes(buf[1:SIZE]), "big") / 1000


def rtc_period(period, ppm):
    """The uplink period in sleep-clock seconds for a clock `ppm` fast."""
    return period * (1 + ppm / 1000000)


def check_wake(now, slot):
    """(trusted, lateness) for a wake at RTC time `now` from stored `slot`.

    lateness is now - slot in seconds (None without a slot).
    """
    if slot is None:
        return False, None
    late = now - slot
    return (-MAX_EARLY_S <= late <= MAX_LATE_S), late


def next_slot(slot, now, period):
    """First slot on the grid of `slot` that is at least 1 s after `now`."""
    nxt = slot + period
    if nxt - now < 1:
        # Fell behind (e.g. a rejoin on the wake path): skip whole periods
        # so the grid stays in phase.
        nxt += ((now - nxt) // period + 1) * period
    return nxt
