"""Uplink slots across deep sleep — pure functions, host-testable.

time.monotonic() starts over at every deep-sleep wake, so a fixed sleep of
"period minus the time code.py was awake" still adds the boot before
code.py (firmware start, Wi-Fi association) to every cycle.

Instead, deep_sleep keeps an absolute grid. Before sleeping, the board
stores the RTC time of the slot it will wake at in alarm.sleep_memory; each
wake sleeps until the slot after that one. That works only if the RTC keeps
running through deep sleep (ESP-IDF keeps system time in the RTC domain —
verified on the XIAO ESP32-S3 Plus, 2026-11-25). A wake that is far from
its stored slot means the RTC did not survive, or the memory is stale:
check_wake() then says so and the caller falls back to the fixed sleep.

The RTC and the wake alarm both run from the ESP32-S3's RC oscillator
during deep sleep, which is off by about a percent (12760 ppm fast on the
first board: a "300 s" grid gave 296.2 s between uplinks). The board can't
see that error, so rtc_period_ms() stretches the grid by a measured ppm.

**Integers only, in milliseconds.** CircuitPython floats are single
precision: near time.time() ~ 9.5e8 (the RTC starts at 2000-01-01) a float
resolves only 64 s, which scrambled the slots on 2026-11-25 (gaps of
211–401 s). CPython's doubles hide that, so the host test asserts ints.

No hardware imports — keep it that way.
"""

MAGIC = 0xA6
SIZE = 7            # MAGIC + 6-byte big-endian slot in milliseconds

# How far from its slot a wake may be (code.py start minus slot) for the
# grid to be trusted. Normal: ~+5..10 s (boot, Wi-Fi association).
MAX_EARLY_MS = 10000
MAX_LATE_MS = 120000


def pack(slot_ms):
    """Bytes to store in alarm.sleep_memory for an RTC slot (int ms)."""
    return bytes((MAGIC,)) + slot_ms.to_bytes(6, "big")


def unpack(buf):
    """The stored slot in int ms, or None if the memory doesn't hold one."""
    if buf is None or len(buf) < SIZE or buf[0] != MAGIC:
        return None
    return int.from_bytes(bytes(buf[1:SIZE]), "big")


def stretch_ms(ms, ppm):
    """`ms` of real time in sleep-clock ms for a clock `ppm` fast (ints)."""
    return ms + ms * ppm // 1000000


def rtc_period_ms(period_s, ppm):
    """The uplink period in sleep-clock ms (ints)."""
    return stretch_ms(period_s * 1000, ppm)


def check_wake(now_ms, slot_ms):
    """(trusted, lateness_ms) for a wake at RTC time `now_ms` from `slot_ms`."""
    if slot_ms is None:
        return False, None
    late = now_ms - slot_ms
    return (-MAX_EARLY_MS <= late <= MAX_LATE_MS), late


def next_slot(slot_ms, now_ms, period_ms):
    """First slot on the grid of `slot_ms` at least 1 s after `now_ms`."""
    nxt = slot_ms + period_ms
    if nxt - now_ms < 1000:
        # Fell behind (e.g. a rejoin on the wake path): skip whole periods
        # so the grid stays in phase.
        nxt += ((now_ms - nxt) // period_ms + 1) * period_ms
    return nxt
