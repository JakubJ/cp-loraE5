"""Thin Seeed LoRa-E5 AT command driver for CircuitPython.

Designed for OTAA on EU868 with ADR off and SF7 fixed. Handles the
+JOIN:/+MSGHEX: event streams, timeouts, retries, AT+LOWPOWER sleep
(sleep() after an uplink; every command wakes the module first) and
downlinks received in the uplink's RX windows (take_downlink()).
Board-independent: the caller passes in the UART (src/board_hw.py).

Reference: LoRa-E5 AT Command Specification V1.1
https://files.seeedstudio.com/products/SenseCAP/LoRa-E5%20mini%20module/LoRa-E5%20AT%20Command%20Specification_V1.1%20.pdf
"""

import time


class ATError(Exception):
    """AT command failed (no OK within timeout, or ERR response)."""


def _to_text(line):
    """Decode a UART line to stripped str without ever raising.

    CircuitPython's bytes.decode() takes no keyword arguments and ignores the
    positional errors="replace" (it still raises UnicodeError), so CPython's
    `line.decode("utf-8", errors="replace")` crashes on-device. Power-up noise
    from the E5 can put non-UTF-8 bytes on the line; drop all but printable ASCII
    in that case.
    """
    try:
        return line.decode("utf-8").strip()
    except UnicodeError:
        return "".join(chr(b) for b in line if 32 <= b < 127).strip()


def _reply_prefix(cmd):
    """`AT` -> `+AT`, `AT+DR=5` -> `+DR`, `AT+ID=DevEui` -> `+ID`."""
    name = cmd[3:] if cmd.startswith("AT+") else cmd
    for sep in "=?":
        name = name.split(sep, 1)[0]
    return "+" + name


def _redact(text):
    """Hide key material in a reply before it is printed.

    The E5 echoes the full AppKey (`+KEY: APPKEY <32 hex>`), and the debug log
    is readable by anyone with the Web Workflow password.
    """
    if text.startswith("+KEY:"):
        head, _, value = text.rpartition(" ")
        if len(value) >= 8:
            return f"{head} {value[:4]}...{value[-4:]}"
    return text


def parse_downlink(text):
    """Parse a downlink line into (port, bytes), or return None.

    The E5 reports a received downlink inside the uplink's event stream, e.g.
    `+MSGHEX: PORT: 10; RX: "0A"` (an empty payload is `RX: ""`). Pure
    function, so it can be checked on the host. The exact format is from the
    Seeed AT spec and not yet seen on our hardware; anything that doesn't
    parse cleanly returns None, so an unexpected shape costs only the
    downlink, never the uplink.
    """
    if "PORT:" not in text or 'RX: "' not in text:
        return None
    try:
        port_part = text.split("PORT:", 1)[1].split(";", 1)[0].strip()
        port = int(port_part)
        data_hex = text.split('RX: "', 1)[1].split('"', 1)[0].replace(" ", "")
        if len(data_hex) % 2:
            return None
        data = bytes(int(data_hex[i:i + 2], 16) for i in range(0, len(data_hex), 2))
    except (ValueError, IndexError):
        return None
    return port, data


def _is_error(text):
    """E5 4.0.x reports `+<NAME>: ERROR(<n>)`; older docs show `+ERR`."""
    return "ERROR(" in text or text.startswith("+ERR")


class LoraE5:
    """Line-oriented AT command interface to the Seeed LoRa-E5 mini."""

    # Seeed LoRa-E5 default AT-mode UART parameters
    DEFAULT_BAUD = 9600

    def __init__(self, uart, debug=False, watchdog=None):
        # The `watchdog` parameter is kept for backward compatibility with
        # earlier code, but ignored: watchdog feeding is currently disabled
        # (see code.py note about CP 10.2.1 RESET-mode bug).
        self._uart = uart
        self._debug = debug
        self._buf = bytearray()
        # We don't know whether the module is asleep: after a deep-sleep wake
        # of the host board it still is (AT+LOWPOWER from the previous run). Assume
        # so; waking an awake module is harmless (see wake()).
        self._asleep = True
        self._lowpower_ok = True
        self._downlink = None

    def take_downlink(self):
        """The (port, bytes) downlink received with the last uplink, or None.

        Cleared on read, so one downlink triggers its action only once.
        """
        dl, self._downlink = self._downlink, None
        return dl

    def _feed(self):
        pass  # no-op while watchdog is disabled

    # --------------------------------------------------------------- helpers
    def _readline(self, timeout):
        """Read one CRLF-terminated line. Returns bytes (possibly empty) or None on timeout."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            # busio.UART.read(n) returns up to n bytes, or None after the
            # UART's own timeout — keep that short (board_hw.UART_TIMEOUT_S):
            # this loop can't end before a read returns.
            chunk = self._uart.read(1)
            if chunk is None:
                continue
            if chunk == b"\n":
                line = bytes(self._buf).strip()
                self._buf = bytearray()
                return line
            if chunk not in (b"\r",):
                self._buf.extend(chunk)
        # Timeout: return whatever we accumulated (possibly empty)
        line = bytes(self._buf).strip()
        self._buf = bytearray()
        return line if line else None

    def _drain(self, timeout=0.05):
        """Discard whatever arrives within `timeout` (used between commands).

        Runs for the whole `timeout`: with a short UART timeout an empty read
        only means "nothing yet", and wake() relies on catching the E5's late
        `+LOWPOWER: WAKEUP` here.
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self._uart.read(64)

    def _send_cmd(self, cmd, expect=None, timeout=2.0, retries=3):
        """Send `cmd` (str) + CRLF; collect response lines until one matches `expect`
        or an error/timeout. Returns the list of response lines on success.

        The E5 (firmware 4.0.x) never answers a bare `OK`: every reply is
        `+<NAME>: ...` (`AT` -> `+AT: OK`, `AT+DR=EU868` -> `+DR: EU868`) and
        failures are `+<NAME>: ERROR(<n>)`. So by default we expect the
        `+<NAME>` prefix derived from `cmd`. After a match we keep reading
        briefly, because some commands reply with several lines.
        """
        if expect is None:
            expect = (_reply_prefix(cmd),)
        self._ensure_awake()
        last_err = None
        for attempt in range(retries):
            self._feed()
            self._drain(0.05)
            self._uart.write((cmd + "\r\n").encode("ascii"))
            lines = []
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                line = self._readline(timeout=min(0.5, deadline - time.monotonic()))
                if line is None:
                    break
                text = _to_text(line)
                if self._debug:
                    print("<<", _redact(text))
                if not text:
                    continue
                lines.append(text)
                if text == cmd.strip():
                    # echo of the command itself
                    continue
                if _is_error(text):
                    last_err = text
                    break
                for ex in expect:
                    if text.startswith(ex):
                        return self._collect_trailing(lines)
            if self._debug:
                print(f"-- retry {attempt + 1}/{retries} for {cmd!r}")
        if last_err:
            raise ATError(f"{cmd} returned {last_err}")
        raise ATError(f"timeout waiting for {expect} after {retries} retries on {cmd!r}")

    def _collect_trailing(self, lines, quiet_s=0.2):
        """Append any further reply lines that arrive within `quiet_s`."""
        while True:
            line = self._readline(timeout=quiet_s)
            if line is None:
                return lines
            text = _to_text(line)
            if self._debug:
                print("<<", _redact(text))
            if text:
                lines.append(text)

    # ------------------------------------------------------------ low power
    def _ensure_awake(self):
        if self._asleep:
            self.wake()

    def wake(self):
        """Wake the E5 from AT+LOWPOWER.

        Any UART byte wakes it, but that byte (and possibly the rest of the
        line) is lost while the MCU leaves stop mode. So send a throwaway
        `AT`, give the module a moment, and discard whatever comes back:
        `+LOWPOWER: WAKEUP` if it was asleep, `+AT: OK` if it was not.
        """
        self._asleep = False
        self._buf = bytearray()
        self._uart.write(b"AT\r\n")
        time.sleep(0.05)
        self._drain(0.3)

    def sleep(self):
        """Put the E5 into stop mode until the next UART byte (AT+LOWPOWER).

        The LoRaWAN session (DevAddr, keys, frame counters) stays in RAM, so
        no rejoin is needed afterwards. Returns True if the module confirmed.
        If the firmware rejects the command we stop trying for this boot
        instead of failing the uplink loop.
        """
        if not self._lowpower_ok:
            return False
        try:
            self._send_cmd("AT+LOWPOWER", timeout=1.0, retries=1)
        except ATError as e:
            print(f"[lora] AT+LOWPOWER not accepted ({e}); module stays awake")
            self._lowpower_ok = False
            return False
        self._asleep = True
        return True

    # --------------------------------------------------------------- commands
    def init(self):
        """Send ATE0 (echo off) and AT (ping). Safe to call repeatedly."""
        try:
            self._send_cmd("ATE0", timeout=1.0, retries=2)
        except ATError:
            # some firmware revisions ACK ATE0 differently; we move on
            pass
        self._send_cmd("AT")  # ping

    def reset(self, settle_s=3.0):
        """Soft-reset the E5. Wait `settle_s` for it to come back."""
        try:
            self._uart.write(b"AT+RESET\r\n")
        except OSError:
            pass
        time.sleep(settle_s)
        self._drain(0.5)

    def get_dev_eui(self):
        """Returns the 16-hex-char DevEUI. Tolerates spaced or unspaced formats."""
        for line in self._send_cmd("AT+ID=DevEui", timeout=2.0):
            if line.startswith("+ID:"):
                raw = line.split(",", 1)[-1].strip().replace(" ", "")
                if len(raw) != 16 or any(c not in "0123456789abcdefABCDEF" for c in raw):
                    raise ATError(f"unexpected DevEui format: {line!r}")
                return raw.upper()
        raise ATError("DevEui not returned")

    def set_join_eui(self, join_eui_hex):
        """Set JoinEUI / AppEUI (16 hex chars = 8 bytes)."""
        if len(join_eui_hex) != 16:
            raise ValueError("JoinEui must be 16 hex chars")
        self._send_cmd(f'AT+ID=AppEui,"{join_eui_hex.upper()}"')

    def set_app_key(self, app_key_hex):
        """Set the OTAA AppKey (32 hex chars = 16 bytes)."""
        if len(app_key_hex) != 32:
            raise ValueError("AppKey must be 32 hex chars")
        self._send_cmd(f'AT+KEY=APPKEY,"{app_key_hex.upper()}"')

    def set_mode_otaa(self):
        self._send_cmd("AT+MODE=LWOTAA")

    def set_region(self, region="EU868"):
        """Select the band. NOTE: AT+DR is overloaded — `AT+DR=EU868` sets the
        BAND, while `AT+DR=5` sets the DATA RATE. See set_data_rate()."""
        self._send_cmd(f"AT+DR={region}")

    def set_data_rate(self, dr):
        """Pin the data rate. EU868: DR0=SF12 ... DR5=SF7BW125.

        Call this AFTER set_region() and set_adr(False): selecting a band
        resets the data rate to that band's default, and with ADR enabled the
        network is free to move it again.
        """
        if not 0 <= dr <= 15:
            raise ValueError("data rate must be 0..15")
        self._send_cmd(f"AT+DR={dr}")

    def get_data_rate(self):
        """Return the module's reported data rate as text, or None.

        The E5 answers `AT+DR` with something like `+DR: DR5`; some firmware
        revisions append the spreading factor and bandwidth. We return whatever
        follows the colon rather than parsing a fixed shape, and return None
        instead of raising — this is a diagnostic, and an unexpected response
        format must not stop the node from joining.
        """
        try:
            lines = self._send_cmd("AT+DR", expect=("+DR",), timeout=2.0, retries=2)
        except ATError:
            return None
        for line in lines:
            if line.startswith("+DR"):
                _, _, rest = line.partition(":")
                return rest.strip() or line.strip()
        return None

    def set_adr(self, on=False):
        self._send_cmd(f"AT+ADR={'ON' if on else 'OFF'}")

    def set_port(self, port):
        if not 1 <= port <= 255:
            raise ValueError("port must be 1..255")
        self._send_cmd(f"AT+PORT={port}")

    def join(self, timeout=15.0):
        """OTAA join. Streams progress to stdout. Returns True on success.

        Reads through to the closing `+JOIN: Done` even after the verdict:
        `Network joined` is followed by `+JOIN: NetID ... DevAddr ...` and
        `+JOIN: Done`, and returning early would leave those lines for the
        next command (send_hex() used to take that `Done` as its own).
        """
        self._feed()
        self._ensure_awake()
        self._drain(0.2)
        self._buf = bytearray()
        self._uart.write(b"AT+JOIN\r\n")
        deadline = time.monotonic() + timeout
        joined = None
        while time.monotonic() < deadline:
            self._feed()
            line = self._readline(timeout=2.0)
            if line is None:
                continue
            text = _to_text(line)
            if not text:
                continue
            if self._debug or not text.startswith("+JOIN:"):
                print("<<", _redact(text))
            if "Network joined" in text:
                joined = True
            elif "Join failed" in text or _is_error(text):
                joined = False
            elif text.startswith("+JOIN: Done") and joined is not None:
                return joined
        return bool(joined)

    def send_hex(self, hex_payload, port=None, confirmed=False, timeout=15.0):
        """Send `hex_payload`. Returns True on Done, False on RX timeout / +CMSGERR.

        A downlink that arrives in the RX windows is kept for take_downlink().
        """
        self._feed()
        if port is not None:
            self.set_port(port)
        if len(hex_payload) % 2 != 0:
            raise ValueError("hex payload must have even length")
        cmd = "AT+CMSGHEX" if confirmed else "AT+MSGHEX"
        prefix = _reply_prefix(cmd) + ":"
        self._feed()
        self._ensure_awake()
        # Discard leftovers (e.g. a late `+JOIN: Done`) so they can't be
        # mistaken for this message's `Done`.
        self._drain(0.2)
        self._buf = bytearray()
        self._downlink = None
        self._uart.write(f'{cmd}="{hex_payload}"\r\n'.encode("ascii"))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self._feed()
            line = self._readline(timeout=2.0)
            if line is None:
                continue
            text = _to_text(line)
            if not text:
                continue
            if self._debug or "Done" not in text:
                print("<<", _redact(text))
            if not text.startswith(prefix):
                continue  # not a reply to this command
            if _is_error(text) or "Please join network first" in text:
                raise ATError(f"{cmd} failed: {text}")
            dl = parse_downlink(text)
            if dl is not None:
                self._downlink = dl
                print(f"[downlink] port {dl[0]} data {dl[1].hex().upper() or '(empty)'}")
            if "Done" in text:
                return True
            if "+CMSGERR" in text or "RX timeout" in text:
                return False
        return False
