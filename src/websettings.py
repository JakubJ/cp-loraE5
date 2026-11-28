"""Web Workflow on demand — pure functions, host-testable.

With LORA_WIFI_* instead of CIRCUITPY_WIFI_* in settings.toml the firmware
stays off Wi-Fi at every deep-sleep wake (cheaper), but then it never
starts the Web Workflow either: on CircuitPython 10.3.2 that needs
CIRCUITPY_WIFI_SSID. So a maintenance downlink switches the keys for the
length of the window:

  code.py   gets the downlink, stores CMD_ENABLE + minutes in
            alarm.sleep_memory, deep-sleeps 1 s
  boot.py   (runs at every real deep-sleep wake, before the firmware's final
            Web Workflow start) renames LORA_WIFI_* -> CIRCUITPY_WIFI_* and
            adds MARKER_KEY, stores CMD_ENABLED
  firmware  connects and starts the Web Workflow from the edited file
  code.py   sees CMD_ENABLED: keeps Wi-Fi on, stays awake for the window
  ...       window over: code.py stores CMD_DISABLE and deep-sleeps; on the
            wake boot.py renames the keys back and removes the marker (that
            wake still joins Wi-Fi once: the firmware's first Web Workflow
            start runs before boot.py; see web_switch.boot())

The marker means "the board switched this, switch it back": a board whose
owner set CIRCUITPY_WIFI_* by hand is never touched. code.py requests the
switch back before every deep sleep while the marker is there, and boot.py
switches back whenever it finds the marker without a switch-on pending, so a
failed or skipped revert (a simulated deep sleep with a REPL attached, a
power-cycle during the window) is retried at the next sleep.

Edits rename keys in place instead of restoring a saved copy, so changes
made over the Web Workflow during the window survive.

CircuitPython constraints: no `re`, no keyword args to decode(). Lines are
handled as text with their own line ending. No hardware imports.
"""

MARKER_KEY = "LORA_WEB_ON"
_WIFI_KEYS = ("SSID", "PASSWORD")

# alarm.sleep_memory layout: [OFFSET] MAGIC, cmd, minutes, check
# (bytes 0..6 belong to src/schedule.py)
OFFSET = 8
SIZE = 4
MAGIC = 0xB7
CMD_ENABLE = 1      # code.py -> boot.py: switch to CIRCUITPY_WIFI_*
CMD_ENABLED = 2     # boot.py -> code.py: switched, open the window
CMD_DISABLE = 3     # code.py -> boot.py: switch back to LORA_WIFI_*
_CMDS = (CMD_ENABLE, CMD_ENABLED, CMD_DISABLE)


def pack(cmd, minutes=0):
    """Bytes for alarm.sleep_memory[OFFSET:OFFSET + SIZE]."""
    minutes = max(0, min(255, int(minutes)))
    return bytes((MAGIC, cmd, minutes, MAGIC ^ cmd ^ minutes ^ 0x5A))


def unpack(buf):
    """(cmd, minutes), or None if the memory holds no valid request.

    After a power-cycle the RTC memory holds whatever it holds; the magic
    byte and the check byte keep that from reading as a request.
    """
    if buf is None or len(buf) < SIZE:
        return None
    magic, cmd, minutes, check = buf[0], buf[1], buf[2], buf[3]
    if magic != MAGIC or cmd not in _CMDS or check != MAGIC ^ cmd ^ minutes ^ 0x5A:
        return None
    return cmd, minutes


def _key(line):
    """The key of a `KEY = value` line, or None (comment, blank, other)."""
    s = line.strip()
    if not s or s.startswith("#") or "=" not in s:
        return None
    return s.split("=", 1)[0].strip()


def _split(text):
    """Lines with their endings kept, and the ending to use for new lines."""
    lines = text.split("\n")
    nl = "\r\n" if "\r\n" in text else "\n"
    return lines, nl


def _rename(line, old, new):
    """Replace the key `old` at the start of `line` by `new`, keeping layout."""
    i = line.find(old)
    return line[:i] + new + line[i + len(old):]


def keys(text):
    return [k for k in (_key(l) for l in text.split("\n")) if k]


def is_switched(text):
    """True if the board itself switched this file to CIRCUITPY_WIFI_*."""
    return MARKER_KEY in keys(text)


def enable(text):
    """LORA_WIFI_* -> CIRCUITPY_WIFI_* plus the marker. New text, or None
    when there is nothing to do (no LORA_WIFI_SSID, or CIRCUITPY_WIFI_SSID
    already set — by hand or by an earlier enable — or no web password,
    without which the firmware won't start the Web Workflow anyway)."""
    ks = keys(text)
    if ("LORA_WIFI_SSID" not in ks or "CIRCUITPY_WIFI_SSID" in ks
            or "CIRCUITPY_WEB_API_PASSWORD" not in ks):
        return None
    lines, nl = _split(text)
    out = []
    for line in lines:
        k = _key(line)
        for name in _WIFI_KEYS:
            if k == "LORA_WIFI_" + name and "CIRCUITPY_WIFI_" + name not in ks:
                line = _rename(line, k, "CIRCUITPY_WIFI_" + name)
        out.append(line)
    body = "\n".join(out)
    if not body.endswith("\n"):
        body += nl
    return body + MARKER_KEY + ' = "1"' + nl


def disable(text):
    """CIRCUITPY_WIFI_* -> LORA_WIFI_*, marker removed. New text, or None
    when the marker is absent (the owner's own setup: leave it alone)."""
    ks = keys(text)
    if MARKER_KEY not in ks:
        return None
    lines, _ = _split(text)
    out = []
    for line in lines:
        k = _key(line)
        if k == MARKER_KEY:
            continue
        for name in _WIFI_KEYS:
            if k == "CIRCUITPY_WIFI_" + name and "LORA_WIFI_" + name not in ks:
                line = _rename(line, k, "LORA_WIFI_" + name)
        out.append(line)
    return "\n".join(out)


def looks_valid(text):
    """Cheap sanity check before a rewritten settings.toml replaces the old
    one: the keys the node can't run without are all there."""
    ks = keys(text)
    return all(k in ks for k in ("LORA_DEVEUI", "LORA_JOINEUI", "LORA_APPKEY"))
