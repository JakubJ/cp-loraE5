"""High-level uplink: encode readings, then send via the LoRa-E5 driver.

This is the single function the main loop calls. Keeping encoding and sending
in their own modules lets us unit-test the encoder on the host (CP can also
run on a desktop) without instantiating UART.
"""

from .cayennelpp import encode_readings


def build_payload(temperature_c, voltage_v=None):
    """Encode readings into a Cayenne LPP hex string ready for AT+MSGHEX.

    `voltage_v=None` omits the voltage channel (RP2350 doesn't expose cpu.voltage).
    """
    return encode_readings(temperature_c, voltage_v)


def send(lora, hex_payload):
    """Send an unconfirmed uplink on the LoRa-E5's currently-configured port.

    Returns True if the module reports Done within timeout, False otherwise.
    Raises ATError if the module returned +ERR (e.g. not joined).
    """
    return lora.send_hex(hex_payload, confirmed=False)
