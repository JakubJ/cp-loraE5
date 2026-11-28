"""Typed access to settings.toml on the CIRCUITPY drive.

We read settings.toml directly from the filesystem rather than via the
frozen `settings` module. CircuitPython normally generates that module
from settings.toml at boot, but on some firmware builds (or if the file
fails to parse in a way the firmware doesn't tolerate) the module is
not created and `import settings` raises ImportError.

Reading the file directly is portable across builds, equally fast (we
parse once and cache), and removes the dependency on firmware internals.

Only the keys we actually need are exposed. Comments (`#`) and blank lines
are ignored. `KEY = "value"` and `KEY=value` are both accepted; values may
be double- or single-quoted; an inline `# comment` after a quoted value
is tolerated. UTF-8 BOM at the start of the file is stripped.

After editing settings.toml you must HARD-RESET the board (power-cycle);
soft reload silently ignores changes — and our cache would also be stale.
"""

_HEX_ALPHABET = set("0123456789ABCDEFabcdef")

_SETTINGS_PATH = "/settings.toml"
_cache = None


def _parse():
    """Parse settings.toml into a dict. Result is cached for the lifetime
    of this module (one settings.toml read per process)."""
    global _cache
    if _cache is not None:
        return _cache

    try:
        with open(_SETTINGS_PATH, "r") as f:
            text = f.read()
    except OSError as e:
        raise RuntimeError(
            f"cannot read {_SETTINGS_PATH}: {e}. "
            "Copy settings.toml.example to settings.toml on CIRCUITPY, "
            "fill in real values, and hard-reset the board."
        )

    # Strip UTF-8 BOM if present (some Windows editors add one)
    if text.startswith("﻿"):
        text = text[1:]

    out = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" not in stripped:
            continue
        key, _, val = stripped.partition("=")
        key = key.strip()
        val = val.strip()
        if not key:
            continue
        # Strip surrounding quotes if present
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
            val = val[1:-1]
        # Tolerate an inline `# comment` after a quoted value:
        #   KEY = "value"  # comment
        # Take only what's between the first pair of quotes.
        if val.startswith('"'):
            end = val.find('"', 1)
            if end != -1:
                val = val[1:end]
        out[key] = val

    _cache = out
    return out


def _req(key):
    s = _parse()
    val = s.get(key)
    if val is None or val == "":
        raise RuntimeError(
            f"settings.toml is missing required key {key!r}. "
            f"Copy settings.toml.example to settings.toml, fill it in, "
            f"copy to CIRCUITPY, and hard-reset the board."
        )
    return val


def _hex(key, chars):
    raw = _req(key).strip().replace(" ", "").upper()
    if len(raw) != chars or any(c not in _HEX_ALPHABET for c in raw):
        raise RuntimeError(
            f"{key} must be {chars // 2}-byte hex ({chars} chars); got {raw!r}"
        )
    return raw


def deveui():
    """Return the DevEUI as 16 uppercase hex chars."""
    return _hex("LORA_DEVEUI", 16)


def joineui():
    """Return the JoinEUI as 16 uppercase hex chars."""
    return _hex("LORA_JOINEUI", 16)


def appkey():
    """Return the AppKey as 32 uppercase hex chars."""
    return _hex("LORA_APPKEY", 32)


def uplink_period_seconds():
    """Return the uplink period (seconds). Defaults to 300 (5 min)."""
    raw = _parse().get("LORA_UPLINK_PERIOD_SECONDS")
    if raw is None:
        return 300
    try:
        n = int(raw)
    except (TypeError, ValueError):
        raise RuntimeError(f"LORA_UPLINK_PERIOD_SECONDS must be an int; got {raw!r}")
    if n < 30:
        raise RuntimeError(
            "LORA_UPLINK_PERIOD_SECONDS must be >= 30 (TTN fair-use policy)."
        )
    return n

def sleep_clock_ppm_key():
    """The settings key that sleep_clock_ppm() reads, chosen by Wi-Fi setup.

    The correction differs between the two configurations (measured
    2026-11-27: 12910 ppm with CIRCUITPY_WIFI_*, ~8360 with LORA_WIFI_*):
    the firmware's Wi-Fi join makes every wake ~8 s longer. So there are
    two keys — _DEV for CIRCUITPY_WIFI_* (firmware joins Wi-Fi at every
    wake, Web Workflow up), _PROD for LORA_WIFI_* — and the plain
    LORA_SLEEP_CLOCK_PPM serves as the fallback for both.
    """
    key = "LORA_SLEEP_CLOCK_PPM_" + ("DEV" if firmware_wifi() else "PROD")
    return key if _opt(key) else "LORA_SLEEP_CLOCK_PPM"


def sleep_clock_ppm():
    """How fast the deep-sleep clock runs (ppm, + = fast). Default 0.

    The ESP32-S3 times deep sleep with its RC oscillator; the board's RTC
    and the wake alarm both run from it, so the error can't be seen from
    the board itself — it is measured from TTN uplink times.
    """
    key = sleep_clock_ppm_key()
    raw = _opt(key)
    if not raw:
        return 0
    try:
        n = int(raw)
    except (TypeError, ValueError):
        raise RuntimeError(f"{key} must be an int; got {raw!r}")
    if abs(n) > 100000:
        raise RuntimeError(f"{key} must be within +-100000 (10 %)")
    return n


def _opt(key):
    """Optional setting: None when absent, "" when explicitly empty."""
    val = _parse().get(key)
    return None if val is None else val.strip()


def uart_pins():
    """LORA_UART_TX / LORA_UART_RX overrides (microcontroller.pin names), or None."""
    return _opt("LORA_UART_TX") or None, _opt("LORA_UART_RX") or None


def battery_pin():
    """LORA_BATTERY_PIN: None = board default, "" = no battery sense, else a pin name."""
    return _opt("LORA_BATTERY_PIN")


def battery_divider():
    """LORA_BATTERY_DIVIDER (V_battery / V_pin), or None for the board default."""
    raw = _opt("LORA_BATTERY_DIVIDER")
    if not raw:
        return None
    try:
        ratio = float(raw)
    except ValueError:
        raise RuntimeError(f"LORA_BATTERY_DIVIDER must be a number; got {raw!r}")
    if ratio < 1.0:
        raise RuntimeError("LORA_BATTERY_DIVIDER must be >= 1.0 (V_battery / V_pin)")
    return ratio


def firmware_wifi():
    """True if CIRCUITPY_WIFI_SSID is set, i.e. the firmware itself connects
    to Wi-Fi at every boot — including every deep-sleep wake."""
    return bool(_opt("CIRCUITPY_WIFI_SSID"))


def web_switched():
    """True if the board itself switched LORA_WIFI_* to CIRCUITPY_WIFI_* for
    a maintenance window (src/websettings.py) and must switch it back."""
    return bool(_opt("LORA_WEB_ON"))


def web_switch_possible():
    """True if a maintenance downlink can bring up the Web Workflow by
    switching LORA_WIFI_* to CIRCUITPY_WIFI_* (src/websettings.py)."""
    return (not firmware_wifi() and bool(_opt("LORA_WIFI_SSID"))
            and bool(_opt("CIRCUITPY_WEB_API_PASSWORD")))


def wifi_credentials():
    """(ssid, password) for code.py to connect with, or (None, None).

    CIRCUITPY_WIFI_* first; LORA_WIFI_* lets deep_sleep keep the credentials
    without the firmware reconnecting on every wake (see README, Power).
    """
    for prefix in ("CIRCUITPY_WIFI_", "LORA_WIFI_"):
        ssid = _opt(prefix + "SSID")
        if ssid:
            return ssid, _opt(prefix + "PASSWORD") or ""
    return None, None


POWER_MODES = ("always_on", "wifi_window", "deep_sleep")


def power_mode():
    """Return LORA_POWER_MODE. Defaults to "always_on" (Wi-Fi never off).

    - always_on:   Wi-Fi and Web Workflow stay up; the board idles awake.
    - wifi_window: Wi-Fi stays up for a service window after a cold boot,
                   then is switched off until the next power-cycle.
    - deep_sleep:  like wifi_window, then the board deep-sleeps between
                   uplinks (code.py restarts on every wake). Needs the
                   `alarm` module (ESP32-S3: yes; CP 10.3.2 on the Pico 2 W:
                   no — code.py then falls back to wifi_window).
    """
    raw = _parse().get("LORA_POWER_MODE")
    if raw is None or raw.strip() == "":
        return "always_on"
    mode = raw.strip().lower()
    if mode not in POWER_MODES:
        raise RuntimeError(
            f"LORA_POWER_MODE must be one of {', '.join(POWER_MODES)}; got {raw!r}"
        )
    return mode
