"""Minimal Cayenne LPP encoder for CircuitPython.

Channel assignments (LoRaWAN port 1):
  1: Temperature (signed 0.1 °C, 2 bytes, MSB first)
  2: Analog Input (signed 0.01, 2 bytes, MSB first) — battery voltage in V

Reference: https://developers.mydevices.com/cayenne/docs/lora/

Use only the original Cayenne LPP types: TTN's built-in CayenneLPP formatter
rejects the whole payload (decoded_payload null) on a type it doesn't know.
0x74 "Voltage" from extended LPP libraries did exactly that (2026-11-24).

Multi-byte values are big-endian (MSB first), as the LPP spec and TTN's
built-in CayenneLPP formatter expect. Sending LSB first makes 36.5 °C decode
as 2790.5 °C.
"""

# Channel IDs
CH_TEMPERATURE = 1
CH_VOLTAGE = 2

# Cayenne LPP data types
LPP_TEMPERATURE = 0x67  # signed 0.1 °C
LPP_ANALOG_INPUT = 0x02  # signed 0.01


def _pack_signed(value):
    if value < -32768 or value > 32767:
        raise ValueError(f"value out of int16 range: {value}")
    if value < 0:
        value += 0x10000
    return value & 0xFFFF


def encode_readings(temperature_c, voltage_v=None):
    """Returns the Cayenne LPP payload as a hex string ready for AT+MSGHEX.

    Either reading may be None (no battery sense wired, or a build whose
    cpu.temperature returns None); that channel is then omitted. 4 bytes per
    channel present.

    Raises ValueError if both readings are None or either is out of
    representable range.
    """
    if temperature_c is None and voltage_v is None:
        raise ValueError("nothing to encode: temperature and voltage are both None")

    buf = bytearray()
    # Channel 1: temperature
    if temperature_c is not None:
        t_raw = _pack_signed(int(round(temperature_c * 10)))
        buf.append(CH_TEMPERATURE)
        buf.append(LPP_TEMPERATURE)
        buf.append((t_raw >> 8) & 0xFF)
        buf.append(t_raw & 0xFF)

    # Channel 2: voltage (skipped if unavailable)
    if voltage_v is not None:
        v_raw = _pack_signed(int(round(voltage_v * 100)))
        buf.append(CH_VOLTAGE)
        buf.append(LPP_ANALOG_INPUT)
        buf.append((v_raw >> 8) & 0xFF)
        buf.append(v_raw & 0xFF)

    return buf.hex().upper()


if __name__ == "__main__":
    # Quick sanity check when running under CP.
    print(encode_readings(42.5, 3.30))      # both channels -> 8 bytes
    print(encode_readings(42.5, None))      # temperature only -> 4 bytes
    print(encode_readings(None, 3.70))      # voltage only -> 4 bytes
