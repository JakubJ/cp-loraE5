# Bring-up checklist — XIAO ESP32-S3 Plus

Order matters: each step checks one new thing, and the join budget (~10 joins
per 24 h, see README) is spent deliberately. Watch the node through TTN
(Console → device → Live data, or the Storage/MQTT API) whenever Wi-Fi is off.

Mark each step with the date and result when done; move verified facts into
README/CLAUDE.md.

## 0. Wiring, unpowered

- [ ] E5 3.3 V pin identified with a meter (E5 alone on its USB-C), see
      `docs/pinout.md`. The XIAO's `3V3` goes there, nothing to `5V`/`VIN`.
- [ ] D0 → E5 RX, D1 ← E5 TX, GND common, 100 kΩ from D0 to 3V3.
- [ ] Divider BAT+ – 1 MΩ – D3 – 1 MΩ – GND, 100 nF D3–GND.
- [ ] Wi-Fi antenna attached. E5 antenna attached (never transmit without it).

## 1. Firmware and files (USB)

- [ ] CircuitPython 10.3.2 (`seeed_xiao_esp32_s3_sense`) installed;
      `CIRCUITPY` drive visible.
- [ ] `settings.toml` with **`LORA_POWER_MODE = "always_on"`** and
      `CIRCUITPY_WIFI_SSID`/`PASSWORD` set (simplest start).
- [ ] Copied `settings.toml`, `src/`, `code.py`, then `boot.py` last.
      Power-cycle.

## 2. First boot, `always_on` — costs 1 join

On USB power is fine here.

- [ ] `GET http://<ip>/cp/version.json` answers; `board_id` is
      `seeed_xiao_esp32_s3_sense`.
- [ ] `tools/watch.py` shows the banner: `Board: Seeed XIAO ESP32-S3 (Plus)`,
      `UART: TX GPIO1 RX GPIO2 Battery: GPIO4 (x2.0)`.
- [ ] E5 init without `not responding` loops; `data rate confirmed`.
- [ ] Join succeeds; TTN shows the uplinks with `temperature_1` and
      `analog_in_2`.
- [ ] `analog_in_2` matches a multimeter on the battery within ~0.05 V. If not,
      adjust `LORA_BATTERY_DIVIDER`; if `n/a`, check the divider.
- [ ] `microcontroller.cpu.temperature` is not `None` (else the temperature
      channel is missing in TTN).
- [ ] Optional: `repl.py --send 'import microcontroller; print(microcontroller.pin.GPIO10)'`
      and measure GPIO10 against BAT+ to settle the `ADC_BAT` question.

## 3. Downlink parser — no join

Still in `always_on`, so nothing changes state.

- [ ] TTN Console → Messaging → Downlink: FPort `10`, payload `0A`.
- [ ] After the next uplink the REPL shows `[downlink] port 10 data 0A` and
      `[maint] Wi-Fi is always on in this mode; downlink ignored`.
      If not, capture the raw `<< +MSGHEX: ...` lines: the format differs from
      the AT spec and `parse_downlink()` needs adjusting.

## 4. `deep_sleep` with firmware Wi-Fi — costs 1 join

- [ ] Set `LORA_POWER_MODE = "deep_sleep"` (keep `CIRCUITPY_WIFI_*`), upload
      `settings.toml` (Web Workflow PUT or USB), **run on the LiPo with USB
      unplugged**, power-cycle.
- [ ] Banner shows `Power: deep_sleep` and the `NOTE` about firmware Wi-Fi.
- [ ] After the 600 s window: `[power] Wi-Fi off`, `[power] deep sleep ~297s`.
- [ ] TTN: uplinks keep coming every ~300 s, **same `dev_addr`**, continuous
      `f_cnt`, no join events, for at least 1 hour. Note the interval drift
      (boot time is not subtracted).
- [ ] Current on the battery lead: deep-sleep floor, and the wake pulse length.

## 5. Maintenance downlink in deep sleep — no join

- [ ] Downlink FPort `10`, payload `05`.
- [ ] Within one period the board answers on `/cp/version.json`; `watch.py`
      shows `[maint] Wi-Fi window open for 5 min`.
- [ ] Deploy something harmless during the window? **No** — a reload is a join.
      Just read the REPL.
- [ ] After the window: Wi-Fi off, deep sleep resumes, same `dev_addr` in TTN.

## 6. `deep_sleep` without firmware Wi-Fi — costs 1 join

- [ ] In `settings.toml` rename `CIRCUITPY_WIFI_SSID`/`PASSWORD` to
      `LORA_WIFI_SSID`/`PASSWORD` (keep `CIRCUITPY_WEB_API_PASSWORD`),
      power-cycle.
- [ ] Does the Web Workflow answer during the power-on window when `code.py`
      made the connection? If **no**: go back to step 4's configuration and
      record that the Web Workflow needs `CIRCUITPY_WIFI_SSID`.
- [ ] If yes: measure the wake pulse again; it should be shorter than in
      step 4 (no association per wake).

## 7. 24-hour run

- [ ] Joins per day (TTN Live data / Storage): expect 0 after the first.
- [ ] Battery voltage trend from TTN Storage.
- [ ] Decide the default for `settings.toml.example` (step 4 vs step 6).

## Open questions this checklist answers

| Question | Step |
|---|---|
| Does `GPIO10` (`ADC_BAT`) sense the battery on the Plus? | 2 |
| Exact downlink line format on E5 firmware 4.0.11 | 3 |
| Does the E5 stay asleep (no random wakes) with the pull-up? | 4 (current, TTN) |
| Deep-sleep current and wake energy | 4, 6 |
| Web Workflow without `CIRCUITPY_WIFI_SSID`? | 6 |
| Does `wifi.radio.enabled = True` + `connect()` restore the Web Workflow? | 5 |
