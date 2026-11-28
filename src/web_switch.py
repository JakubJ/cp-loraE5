"""Web Workflow on demand — the on-device half (see src/websettings.py).

boot() runs from boot.py at every boot, including every real deep-sleep
wake, before the firmware's second (final) Web Workflow start, so a
switch-on takes effect in the same boot (see boot() for why a switch-back
only takes effect at the next one). It does nothing unless
code.py left a request in alarm.sleep_memory, settings.toml still carries
the switch marker, or an earlier edit of settings.toml was interrupted, so
a normal wake only reads 4 bytes, lists the root directory and reads
settings.toml (~1 kB). Every action is logged to web_switch.log.

request() and take() are for code.py.

Every step is guarded by the caller (boot.py wraps boot() in try/except):
a failure here must never stop the board from booting.
"""

from src import websettings as ws

ROOT = "/"                  # CIRCUITPY (a temp dir in host tests)
SETTINGS = "settings.toml"
NEW = "settings.new"        # the rewritten file, before it replaces SETTINGS
BAK = "settings.bak"        # SETTINGS while NEW is renamed into place
LOG = "web_switch.log"      # what boot() did, for reading over the web
LOG_MAX = 2048              # bytes; the older half is dropped beyond this


def _p(name):
    return ROOT + name


def _memory():
    import alarm
    return alarm.sleep_memory


def _read():
    try:
        return ws.unpack(_memory()[ws.OFFSET:ws.OFFSET + ws.SIZE])
    except Exception:
        return None


def _write(cmd, minutes=0):
    data = ws.pack(cmd, minutes) if cmd else bytes(ws.SIZE)
    _memory()[ws.OFFSET:ws.OFFSET + ws.SIZE] = data


def request(cmd, minutes=0):
    """code.py: leave a request for boot.py at the next wake."""
    _write(cmd, minutes)


def take():
    """code.py: (cmd, minutes) left for this run, cleared once read; or None."""
    req = _read()
    if req is not None:
        try:
            _write(0)
        except Exception:
            pass
    return req


def _exists(os, name):
    try:
        os.stat(name)
        return True
    except OSError:
        return False


def _remove(os, name):
    if _exists(os, name):
        os.remove(name)


def _read_text(name):
    with open(name, "r") as f:
        return f.read()


def _heal(os):
    """Finish or undo an edit that a reset interrupted."""
    if not _exists(os, _p(SETTINGS)):
        for name in (NEW, BAK):
            if _exists(os, _p(name)) and ws.looks_valid(_read_text(_p(name))):
                os.rename(_p(name), _p(SETTINGS))
                print("[web] settings.toml restored from", name)
                break
    _remove(os, _p(NEW))
    _remove(os, _p(BAK))


def _edit(os, change):
    """Rewrite settings.toml with change(text). True if it was rewritten."""
    path, new_path, bak = _p(SETTINGS), _p(NEW), _p(BAK)
    old = _read_text(path)
    new = change(old)
    if new is None:
        return False
    if not ws.looks_valid(new):
        print("[web] rewritten settings.toml looks wrong; left as it was")
        return False
    with open(new_path, "w") as f:
        f.write(new)
    if _read_text(new_path) != new:
        print("[web] settings.new did not read back; left as it was")
        _remove(os, new_path)
        return False
    # FAT can't rename onto an existing file: move the old one aside first.
    # A reset between the renames is undone by _heal() at the next boot.
    _remove(os, bak)
    os.rename(path, bak)
    os.rename(new_path, path)
    os.remove(bak)
    return True


def _log(os, msg):
    """Append a line to LOG (needs the filesystem writable); best effort.

    boot_out.txt only shows the latest boot, and the switch happens at
    wakes nobody watches, so each action is kept here; read it over the
    Web Workflow at the next window. Lines start with the RTC time in s.
    """
    print("[web]", msg)
    try:
        import time
        line = "%d %s\n" % (time.time(), msg)
        path = _p(LOG)
        old = _read_text(path) if _exists(os, path) else ""
        if len(old) + len(line) > LOG_MAX:
            old = old[-(LOG_MAX // 2):]
            old = old[old.find("\n") + 1:]
        with open(path, "w") as f:
            f.write(old + line)
    except Exception as e:
        print("[web] log failed:", e)


def boot():
    """boot.py: carry out a pending request before the Web Workflow starts.

    Switching back doesn't depend on the request alone: whenever
    settings.toml carries the marker and no switch-on is pending, the
    window is over (or the board was reset during it), so it goes back to
    LORA_WIFI_*.

    The wake that switches back still joins Wi-Fi once: the firmware
    starts the Web Workflow twice per boot, in start_mp() before boot.py
    runs (main.c, run_boot_py) and again after it. Switching on works
    because the second start sees the new keys; switching back can't stop
    the connection the first start already made (seen 2026-11-28: log says
    "switched back" at 09:48, Web Workflow answered in that same wake).
    code.py turns Wi-Fi off as usual; from the next wake on there's none.
    """
    import os
    req = _read()
    cmd = req[0] if req is not None else 0
    names = os.listdir(ROOT)
    broken = SETTINGS not in names or NEW in names or BAK in names
    marker = False
    if SETTINGS in names:
        try:
            marker = ws.MARKER_KEY in ws.keys(_read_text(_p(SETTINGS)))
        except Exception:
            pass
    enable = cmd == ws.CMD_ENABLE
    disable = not enable and (cmd == ws.CMD_DISABLE or marker)
    if not (enable or disable or broken):
        return
    import storage
    storage.remount("/", readonly=False)
    try:
        try:
            if broken:
                _heal(os)
                _log(os, "healed an interrupted settings.toml edit")
            if enable:
                changed = _edit(os, ws.enable)
                on = "CIRCUITPY_WIFI_SSID" in ws.keys(_read_text(_p(SETTINGS)))
                _write(ws.CMD_ENABLED if on else 0, req[1])
                _log(os, "enable %d min: %s" % (req[1], "switched to CIRCUITPY_WIFI_*"
                     if changed else "already on" if on else "not possible (no "
                     "LORA_WIFI_SSID or no CIRCUITPY_WEB_API_PASSWORD)"))
            elif disable:
                changed = _edit(os, ws.disable)
                _write(0)
                _log(os, "disable (%s): %s" % (
                    "requested" if cmd == ws.CMD_DISABLE
                    else "marker without a request, sleep memory %r" % (req,),
                    "switched back to LORA_WIFI_*" if changed
                    else "nothing to do (no marker)"))
        except Exception as e:
            _log(os, "error %s: %s (request %r, marker %r)"
                 % (type(e).__name__, e, req, marker))
            raise
    finally:
        storage.remount("/", readonly=True)
