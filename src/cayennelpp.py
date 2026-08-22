"""Minimal Cayenne LPP encoder for CircuitPython.

Channel assignments (LoRaWAN port 1):
  1: Temperature (signed 0.1 °C, 2 bytes, LSB first)
  2: Analog Input (unsigned 0.01 V, 2 bytes, LSB first) — VSYS voltage

Reference: https://developers.mydevices.com/cayenne/docs/lora/
"""

# Channel IDs
CH_TEMPERATURE = 1
CH_VOLTAGE = 2

# Cayenne LPP data types
LPP_TEMPERATURE = 0x67  # signed 0.1 °C
LPP_ANALOG_INPUT = 0x74  # unsigned 0.01 V


def _pack_signed(value):
    if value < -32768 or value > 32767:
        raise ValueError(f"value out of int16 range: {value}")
    if value < 0:
        value += 0x10000
    return value & 0xFFFF


def _pack_unsigned(value):
    if value < 0 or value > 65535:
        raise ValueError(f"value out of uint16 range: {value}")
    return value


def encode_readings(temperature_c, voltage_v):
    """Returns the Cayenne LPP payload as a hex string ready for AT+MSGHEX.

    Raises ValueError if either reading is out of representable range.
    """
    t_raw = _pack_signed(int(round(temperature_c * 10)))
    v_raw = _pack_unsigned(int(round(voltage_v * 100)))

    buf = bytearray(8)
    # Channel 1: temperature
    buf[0] = CH_TEMPERATURE
    buf[1] = LPP_TEMPERATURE
    buf[2] = t_raw & 0xFF
    buf[3] = (t_raw >> 8) & 0xFF
    # Channel 2: voltage
    buf[4] = CH_VOLTAGE
    buf[5] = LPP_ANALOG_INPUT
    buf[6] = v_raw & 0xFF
    buf[7] = (v_raw >> 8) & 0xFF

    return buf.hex().upper()


if __name__ == "__main__":
    # Quick sanity check when running under CP: prints the encoded payload.
    print(encode_readings(42.5, 3.30))
