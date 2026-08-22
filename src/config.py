"""Typed access to settings.toml on the CIRCUITPY drive.

CircuitPython firmware parses settings.toml at boot and exposes its keys via
the `settings` module. This module reads our custom LORA_* keys with
validation and clear error messages pointing to settings.toml.example.

The user copies settings.toml.example -> settings.toml on the CIRCUITPY drive,
fills in real values, and HARD-RESETS the Pico (soft reload silently ignores
settings.toml changes).
"""

import settings


_HEX_ALPHABET = set("0123456789ABCDEFabcdef")


def _req(key):
    val = getattr(settings, key, None)
    if val is None or val == "":
        raise RuntimeError(
            f"settings.toml is missing required key {key!r}. "
            f"Copy settings.toml.example to settings.toml, fill it in, "
            f"copy to CIRCUITPY, and hard-reset the Pico."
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
    raw = getattr(settings, "LORA_UPLINK_PERIOD_SECONDS", None)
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
