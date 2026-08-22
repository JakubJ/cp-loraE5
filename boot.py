# Runs once at hard reset, before code.py.
#
# There is no networking to do here: the CircuitPython firmware brings up Wi-Fi
# from settings.toml before code.py runs, which is why code.py only waits on
# wifi.radio.connected and never calls wifi.radio.connect().
#
# The one job of this file is to hand the filesystem to CircuitPython and the
# Web Workflow. While the USB mass-storage drive is enabled the host owns the
# filesystem, the device cannot write to it, and Web Workflow uploads are
# rejected with HTTP 409 (see the 409 branch in tools/deploy.py).
#
# Trade-off: CIRCUITPY no longer mounts over USB. Copy settings.toml before
# deploying this file, and boot into safe mode (where boot.py is skipped) if
# you need the drive back.
import storage

storage.disable_usb_drive()
