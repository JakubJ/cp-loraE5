# Bring-up checklist — XIAO ESP32-S3 Plus

Order matters: each step checks one new thing, and the join budget (~10 joins
per 24 h, see README) is spent deliberately. Watch the node through TTN
(Console → device → Live data, or the Storage/MQTT API) whenever Wi-Fi is off.

Mark each step with the date and result when done; move verified facts into
README/CLAUDE.md. All times below are Europe/Prague (CET, UTC+1).

## Status 2026-11-24

Board: XIAO ESP32-S3 Plus, MAC `28:84:85:8A:C0:2C`, Web Workflow at
`172.28.3.14`, hostname `cpy-esp32_s3_sense-2884858ac02c`. All current
readings were taken with a POWER-Z USB-C meter between a USB-C power bank
and the XIAO's USB-C, **no battery fitted** — see [Current
measurements](#current-measurements-2026-11-24-usb-power-no-battery).

Done: steps 0–2 except the battery channel, step 4's wake path (on USB
power, ~10 min, not the 1-hour run). Not done: step 3 (downlink), 5, 6, 7,
everything that needs the LiPo.

## 0. Wiring, unpowered

- [x] E5 fed on its 3.3 V rail from the XIAO's `3V3`, nothing on `5V`/`VIN`
      (2026-11-24; works — E5 answers, joins and transmits).
- [x] D0 → E5 RX, D1 ← E5 TX, GND common, 100 kΩ from D0 to 3V3 (2026-11-24,
      breadboard).
- [ ] Divider BAT+ – 1 MΩ – D3 – 1 MΩ – GND, 100 nF D3–GND. The two 1 MΩ
      fitted 2026-11-24; the 100 nF not confirmed yet. Battery sense is
      disabled on the board (`LORA_BATTERY_PIN = ""`) until a LiPo is fitted:
      with D3 floating it read 3.57–4.35 V of noise.
- [x] Antennas attached (both radios work).

## 1. Firmware and files (USB)

- [x] CircuitPython 10.3.2 (`seeed_xiao_esp32_s3_sense`), build 2026-11-11.
- [x] `settings.toml` with `LORA_POWER_MODE = "always_on"` and
      `CIRCUITPY_WIFI_SSID`/`PASSWORD`.
- [x] Copied over USB, power-cycled (2026-11-24). `boot.py` works: the
      Web Workflow reports `writable: true`, and `deploy.py` uploads.
      The copied `settings.toml` contained the host-only `TTN_API_KEY` —
      removed from the board's copy the same day; copy the board file from
      `settings.toml.example`, not from the local file.

## 2. First boot, `always_on` — costs 1 join

On USB power is fine here.

- [x] `GET http://<ip>/cp/version.json` answers; `board_id` is
      `seeed_xiao_esp32_s3_sense`.
- [ ] `tools/watch.py` shows the banner: `Board: Seeed XIAO ESP32-S3 (Plus)`,
      `UART: TX GPIO1 RX GPIO2 Battery: GPIO4 (x2.0)`. (Not captured yet —
      `watch.py` attached after the banner every time.)
- [x] E5 init without `not responding` loops; `data rate confirmed: DR5`
      (2026-11-24, `+DR: EU868 DR5  SF7  BW125K`).
- [x] Joins succeed (sessions from 20:31, 20:49, 20:59, 22:10; first
      attempt wherever the REPL showed it).
      Uplinks every 300 s at SF7; TTN `consumed_airtime` 51.5 ms (4 bytes) /
      56.6 ms (8 bytes). RSSI −37…−41 dBm, SNR ~9.5 dB on the bench.
- [x] **Bug found and fixed:** with the battery channel, TTN decoded every
      uplink to `decoded_payload: null` — the encoder used the extended-LPP
      type `0x74`, which TTN's CayenneLPP formatter doesn't know. Now Analog
      Input `0x02` (commit 9755c51). Temperature-only uplinks decode
      (`{"temperature_1": 43.9}`); `analog_in_2` with `0x02` is **not yet
      seen on TTN** — needs the battery.
- [ ] `analog_in_2` matches a multimeter on the battery within ~0.05 V. If not,
      adjust `LORA_BATTERY_DIVIDER`; if `n/a`, check the divider.
- [x] `microcontroller.cpu.temperature` is not `None`. It reads the die:
      ~44–46 °C with Wi-Fi on, ~31–33 °C between deep sleeps.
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

- [x] Set `LORA_POWER_MODE = "deep_sleep"` (keep `CIRCUITPY_WIFI_*`) by
      Web Workflow PUT, power-cycled (2026-11-24, 20:59). **On USB power from
      a power bank, not the LiPo** — none fitted yet.
- [ ] Banner shows `Power: deep_sleep` and the `NOTE` about firmware Wi-Fi.
      (Not captured.)
- [x] After the 600 s window the node went quiet on the network at the
      expected time and current dropped (21:10).
- [x] **Wake path works on hardware** (2026-11-24): same `dev_addr`
      `260B1C54`, continuous `f_cnt`, no join —
      21:09:42 FCnt 2 (last before sleep), 21:14:44 FCnt 3, 21:19:49 FCnt 4.
      The E5 keeps its session across the XIAO's deep sleep.
      Drift: +2 s, then +5 s per cycle (boot + firmware Wi-Fi association are
      not subtracted). Still to do: the 1-hour run.
- [ ] Current on the battery lead: deep-sleep floor, and the wake pulse length.
      On USB only so far (see below): floor 42 mA, wake pulse ~20–30 s at
      ~100 mA. The battery measurement is what counts.

### Current measurements 2026-11-24 (USB power, no battery)

POWER-Z meter between a USB-C power bank and the XIAO. The power bank only
enables VBUS while a sink is attached, so the meter cannot be read with no
load, and its own consumption is unknown.

| State | XIAO + E5 | XIAO alone |
|---|---|---|
| Awake, Wi-Fi on (always_on / window) | 80–125 mA, spikes to 150 mA | 110–159 mA (retrying E5 init) |
| Awake, Wi-Fi off | — | 73 mA |
| Deep sleep (`code.py`-initiated) | **42 mA** | **42 mA** |
| Wake burst (firmware Wi-Fi association + uplink) | ~100 mA for 20–30 s | — |

Conclusions:

- The E5 mini adds nothing measurable in sleep: the 42 mA floor is the
  same with and without it. No LEDs are lit on either board.
- The ESP32-S3 really deep-sleeps (42 mA < 73 mA awake without Wi-Fi), so
  the floor comes from outside the chip: the XIAO's USB input path (charger
  IC with no battery, regulator) and/or the meter itself. Seeed's 33.5 µA is
  specified on the battery. **Measure on the LiPo with a multimeter in series
  on BAT+ before drawing conclusions.**
- `alarm.exit_and_deep_sleep_until_alarms()` typed into the Web Workflow
  REPL does **not** deep-sleep: 97 mA steady, board unreachable, needed a
  power-cycle. Test deep sleep from `code.py` only, with no REPL attached.
  (The XIAO-alone row used a temporary `code.py`: 90 s with Wi-Fi after a
  cold boot, then 240 s sleep / 60 s awake without Wi-Fi.)
- Uplink 22:10 (FCnt 0 after a join) never reached TTN although the E5
  reported `+MSGHEX: Done`; FCnt 1 arrived. Occasional loss, not a pattern
  so far.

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
| Does the E5 stay asleep (no random wakes) with the pull-up? | 4 (current, TTN) — no extra draw seen on USB, 2026-11-24 |
| Deep-sleep current and wake energy | 4, 6 — USB only so far: 42 mA floor (not the chip), ~20–30 s wake burst |
| Web Workflow without `CIRCUITPY_WIFI_SSID`? | 6 |
| Does `wifi.radio.enabled = True` + `connect()` restore the Web Workflow? | 5 |
