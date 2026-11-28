# Runs at every hard reset and every real deep-sleep wake, before code.py.
# The firmware tries to start the Web Workflow both before and after this
# file runs; the start after it is the one that picks up settings.toml
# changes made here (see src/web_switch.py, boot()).
#
# There is no networking to do here: with CIRCUITPY_WIFI_SSID in settings.toml
# the CircuitPython firmware brings up Wi-Fi itself, and otherwise code.py
# connects when it needs to (see code.py, Wi-Fi).
#
# Job 1: hand the filesystem to CircuitPython and the Web Workflow. While
# the USB mass-storage drive is enabled the host owns the filesystem, the
# device cannot write to it, and Web Workflow uploads are rejected with
# HTTP 409 (see the 409 branch in tools/deploy.py).
#
# Trade-off: CIRCUITPY no longer mounts over USB. Copy settings.toml before
# deploying this file, and boot into safe mode (where boot.py is skipped) if
# you need the drive back.
#
# Job 2: Web Workflow on demand (src/web_switch.py). When code.py asked for
# it before its last deep sleep, switch settings.toml between LORA_WIFI_*
# and CIRCUITPY_WIFI_* — here, because the firmware reads CIRCUITPY_WIFI_SSID
# right after boot.py to decide whether to start the Web Workflow. Nothing
# to do on a normal wake. Never let it stop the boot.
import storage

storage.disable_usb_drive()

try:
    from src import web_switch
    web_switch.boot()
except Exception as e:
    print("[web] boot.py switch failed:", type(e).__name__, e)
