# Bring-up checklist — XIAO ESP32-S3 Plus

Order matters: each step checks one new thing, and the join budget (~10 joins
per 24 h, see README) is spent deliberately. Watch the node through TTN
(Console → device → Live data, or the Storage/MQTT API) whenever Wi-Fi is off.

Mark each step with the date and result when done; move verified facts into
README/CLAUDE.md. All times below are Europe/Prague (CET, UTC+1).

## Status 2026-11-28

Board: XIAO ESP32-S3 Plus, MAC `28:84:85:8A:C0:2C` (give it a DHCP
reservation: the address changed between windows), hostname `cpy-esp32_s3_sense-2884858ac02c`. All current
readings were taken with USB-C meters between a USB-C power bank and the
XIAO's USB-C, **no battery fitted** — see [Current
measurements](#current-measurements-2026-11-24-usb-power-no-battery).

Done: steps 0–2 except the battery channel; step 4 including a 7-hour
overnight run ([Night run](#night-run-2026-11-2425-deep_sleep-usb-power));
step 5 (maintenance downlink in deep sleep), which also settles step 3's
parser question; step 6 (answer: no Web Workflow without
`CIRCUITPY_WIFI_SSID`); the schedule-drift fix; step 7's 24-hour run on
USB power ([Day run](#day-run-2026-11-2526-deep_sleep-usb-power): no
join, 299.96 s mean, −0.5 s/h, with `LORA_SLEEP_CLOCK_PPM = "12760"`);
since 2026-11-27 production keys (`LORA_WIFI_*`) with the Web Workflow on
demand (step 6), the 20 ms UART timeout and RX1 delay 2 s: a wake is
7.4 s / 384 mA·s, 1.3 mA average (README, Power consumption).
Not done: everything that needs the LiPo. Joins on 2026-11-25: 09:00,
09:06, 09:17, 11:17, 13:33; none since.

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
- [x] `analog_in_2` matches a multimeter on the battery within ~0.05 V
      (2026-11-28, 1S LiPo, during a maintenance window): GPIO4 read
      1.828 V, i.e. 3.656 V with the nominal 2.0 against 3.715 V on the
      voltmeter, so `LORA_BATTERY_DIVIDER = "2.032"`; the next uplink
      decoded to `{"analog_in_2": 3.71, ...}`. `GPIO10` (`ADC_BAT`) floats
      — no on-board divider on the Plus.
- [x] `microcontroller.cpu.temperature` is not `None`. It reads the die:
      ~44–46 °C with Wi-Fi on, ~31–33 °C between deep sleeps.
- [ ] Optional: `repl.py --send 'import microcontroller; print(microcontroller.pin.GPIO10)'`
      and measure GPIO10 against BAT+ to settle the `ADC_BAT` question.

## 3. Downlink parser — no join

Still in `always_on`, so nothing changes state.

**Skipped (2026-11-25):** the board was already in `deep_sleep`, and step 5
showed that `parse_downlink()` understands the E5's downlink line on
firmware 4.0.11 (the window opened). The raw `+MSGHEX` line itself was not
captured — `watch.py` attached after it.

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
      not subtracted).
- [x] Long run: 7 h 13 min overnight, 86 uplinks, one session, no FCnt gaps,
      no rejoin (2026-11-24/25, see [Night run](#night-run-2026-11-2425-deep_sleep-usb-power)).
- [x] **Schedule drift fixed in two steps** (2026-11-25):
      1. `src/schedule.py`: each wake sleeps until the next slot of an
         absolute RTC grid kept in `alarm.sleep_memory`, instead of a fixed
         length. Deployed 08:58; from 09:32 the RTC check passed on every
         wake (no fallback) — the RTC survives deep sleep. The +5.7 s per
         cycle is gone, but the gaps became **296.22 s** (16 cycles
         09:27–10:46, min 293.6, max 298.6; the jitter is the whole-second
         `time.time()`): the RTC and the wake alarm run from the RC
         oscillator, which is ~12760 ppm fast on this board. Last night's
         305.65 s was therefore ~296 s of sleep plus ~9.5 s of wake.
      2. `LORA_SLEEP_CLOCK_PPM` stretches the grid by the measured error
         (host simulation: 300.13 s mean). The RC error drifts with
         temperature; re-measure in the final enclosure.
      3. **First deploy failed** (commit f6692d8, power-cycled 11:17,
         `LORA_SLEEP_CLOCK_PPM = "12760"` on the board): gaps 308, 305,
         305, 306 s, then a repeating 211 / 401 / 337 / 275 s pattern from
         11:47. Cause: that version kept slots as floats (`time.time() +
         seconds`, ms), and CircuitPython floats are single precision — at
         ~9.5e8 s they resolve 64 s. The host test used CPython doubles.
         Fixed with integer ms throughout; the host test now asserts ints
         and models float32 for the alarm length.
      4. **Verified** (commit 7f404d4, checked on the device REPL, then
         power-cycled 13:33, DevAddr `260B081C`): 12 deep-sleep cycles
         13:49:11 → 14:49:09, mean **299.85 s**, min 298.74, max 300.63 —
         −2 s per hour, against +68 s/h before the grid and −45 s/h with
         the grid alone. Over the full day the residual turned out to be
         −144 ppm, not this hour's ~500 ppm (see [Day
         run](#day-run-2026-11-2526-deep_sleep-usb-power)).
- [ ] Current on the battery lead: deep-sleep floor, and the wake pulse length.
      On USB only so far (see below): floor ~0 mA on a second meter (the
      42 mA was the first meter's own draw), wake pulse ~20–30 s at ~100 mA.
      2026-11-27, 2.8 h at 100 samples/s (`docs/pd.sqlite`, 45 MB):
      wake 22.0 s, 1468 mA·s (boot 1.9 s, firmware Wi-Fi 4.4 s at 85 mA,
      `code.py` 12.3 s at 58 mA with the 50 ms LoRa TX, 3.7 s at 88 mA
      before sleep), sleep below the meter's 1 mA resolution, 4.9 mA
      average — chart and table in README, Power consumption.
      The battery measurement is what counts.

### Current measurements 2026-11-24 (USB power, no battery)

POWER-Z KM003C meter between a USB-C power bank and the XIAO. The power
bank only enables VBUS while a sink is attached, so the meter cannot be read
with no load.

> **Correction (2026-11-24 evening): the 42 mA floor is the meter, not the
> board.** The KM003C powers itself from the measured line unless its
> auxiliary USB-C port is supplied, and that draw shows up in its reading
> (its display goes off when the board is unplugged). With a different USB
> meter the same setup reads 40–70 mA during the power-on window, one
> ~100 mA spike at the first sleep-wake uplink, and **~0 mA in deep sleep**
> (below that meter's resolution). Subtract ~40 mA from every row below;
> the µA floor still needs a multimeter on the battery lead.

| State | XIAO + E5 | XIAO alone |
|---|---|---|
| Awake, Wi-Fi on (always_on / window) | 80–125 mA, spikes to 150 mA | 110–159 mA (retrying E5 init) |
| Awake, Wi-Fi off | — | 73 mA |
| Deep sleep (`code.py`-initiated) | **42 mA** | **42 mA** |
| Wake burst (firmware Wi-Fi association + uplink) | ~100 mA for 20–30 s; measured 2026-11-27: 22 s, 67 mA mean | — |

Conclusions:

- The E5 mini adds nothing measurable in sleep: the 42 mA floor is the
  same with and without it. No LEDs are lit on either board.
- The ESP32-S3 really deep-sleeps (42 mA < 73 mA awake without Wi-Fi), and
  the 42 mA floor turned out to be the meter itself (see the correction
  above). Seeed's 33.5 µA is specified on the battery. **Measure on the LiPo
  with a multimeter in series on BAT+ for the real floor.**
- `alarm.exit_and_deep_sleep_until_alarms()` typed into the Web Workflow
  REPL does **not** deep-sleep: 97 mA steady, board unreachable, needed a
  power-cycle. Test deep sleep from `code.py` only, with no REPL attached.
  (The XIAO-alone row used a temporary `code.py`: 90 s with Wi-Fi after a
  cold boot, then 240 s sleep / 60 s awake without Wi-Fi.)
- Uplink 22:10 (FCnt 0 after a join) never reached TTN although the E5
  reported `+MSGHEX: Done`; FCnt 1 arrived. Occasional loss, not a pattern
  so far (none lost in the night run).

### Night run 2026-11-24/25 (`deep_sleep`, USB power)

Power-cycled at ~22:40 with `LORA_POWER_MODE = "deep_sleep"` and
`CIRCUITPY_WIFI_*` set (firmware Wi-Fi on every wake), battery sense off.
Data from the TTN Storage Integration:

| | |
|---|---|
| Uplinks | 86, 22:40:59 → 05:53:59, all DevAddr `260BA913`, FCnt 0–85, **no gaps, no rejoin** |
| Interval | mean 305.65 s, median 305.79, min 299.99, max 306.80, σ 0.88 s; none outside 290–330 s |
| Payload | 0 × `decoded_payload: null`; temperature 23.9–34.9 °C (mean 26.2, settles near room temperature) |
| Radio | SF7 only; uplink airtime 4.43 s overnight (~14.6 s per 24 h at this rate) |
| Gateways | `eui-3133303720005200` heard 85 of 86 at −38…−44 dBm; a distant gateway (32, −113…−117 dBm) and Packet Broker (16, −118…−121 dBm) covered the rest |

Findings:

- **The wake path is solid:** 7 hours of deep-sleep wakes on one session,
  the E5 kept its session and FCnt throughout.
- **Schedule drift +5.7 s per cycle**, very steady: the time from wake to
  `code.py` (boot + firmware Wi-Fi association) is not subtracted from the
  sleep. ~283 uplinks/day instead of 288. While the board stays awake (the
  maintenance window below) the interval is exactly 300 s, which confirms
  the cause. Fix: sleep until the next 5-minute mark of a clock that runs
  through deep sleep instead of a fixed length.
- Joins on 2026-11-24 (20:31, 20:49, 20:59, 22:10, 22:23, 22:40): 6 × at most
  1.48 s (SF12) ≈ 9 s, plus uplinks — well inside 30 s per 24 h.

## 5. Maintenance downlink in deep sleep — no join

Done 2026-11-25 on USB power, board in `deep_sleep` with `CIRCUITPY_WIFI_*`
set (sent from the TTN Console; the host's read-only API key can't queue
downlinks).

- [x] Downlink FPort `10`, payload `0A` (10 min) — queued in the Console,
      delivered after the 08:16:45 uplink (FCnt 113).
- [x] The board answered on `/cp/version.json` at 08:17:14, ~30 s after the
      uplink: `_wifi_on()` from `code.py` (with `wifi.radio.enabled = True`
      after the wake path had switched it off) brings the Web Workflow back.
      The `[maint]` line itself was not captured — `watch.py` attached later
      and showed the in-window uplink 08:21:45
      (`[uplink] temp=35.9C vbat=n/a -> 01670167`, `+MSGHEX: Done`,
      `+LOWPOWER: SLEEP`).
- [x] Deploy something harmless during the window? **No** — a reload is a
      join. Only read the REPL.
- [x] During the window: uplinks 08:21:45, 08:26:45, 08:31:45 (FCnt 114–116),
      exactly 300 s apart, chip 36–41 °C.
- [x] After the window: the board dropped off the network at 08:32:01, the
      next uplink came after a deep sleep at 08:37:04 (FCnt 117, 29.9 °C),
      same DevAddr `260BA913`, no join.
- Window length is rounded **up to the next uplink**: the window is only
  checked after an uplink, so 10 min opened ~5 s after an uplink became
  ~15 min (it ended 5 s after the 08:26:45 uplink). Harmless; ask for one
  minute less if the length matters.
- The first sleep after the window took 319 s (08:31:45 → 08:37:04) instead
  of the usual ~305.7 s — ~14 s extra, cause unknown (Wi-Fi shutdown, or
  association at the first wake). Watch whether it repeats.
- Repeated later the same morning: a second Console downlink, Wi-Fi came up
  again.

## 6. `deep_sleep` without firmware Wi-Fi — costs 1 join

**Result 2026-11-25: no Web Workflow without `CIRCUITPY_WIFI_SSID`.** Back
to step 4's configuration. Cost: 3 joins (09:00, 09:06 USB re-plug, 09:17).

- [x] Renamed `CIRCUITPY_WIFI_SSID`/`PASSWORD` to `LORA_WIFI_SSID`/`PASSWORD`
      over the Web Workflow during a maintenance window, power-cycled at
      08:59.
- [x] Web Workflow during the power-on window: **no**. `code.py` connected
      (ping answered at 172.28.3.14) but port 80 refused connections.
      Over the USB serial REPL: after Ctrl-C, "Code done running" dropped
      the connection `code.py` had made (`ipv4_address None`); a manual
      `wifi.radio.connect()` from the REPL got the address back, port 80
      still refused. `os.getenv("CIRCUITPY_WEB_API_PASSWORD")` was set,
      `CIRCUITPY_WIFI_SSID` was not — on 10.3.2 the firmware starts the
      HTTP server only with the SSID set.
- [x] Renamed back over the serial REPL (`storage.remount("/", False)`
      works there because `boot.py` disabled the USB drive), power bank
      again: Web Workflow answered at 09:16:39.
- [x] **Web Workflow on demand** (2026-11-27/28, power bank, no join): a
      maintenance downlink makes `code.py` deep-sleep 1 s, `boot.py`
      renames the keys to `CIRCUITPY_WIFI_*` (plus a marker) and the
      firmware starts the Web Workflow 13 s after the uplink; the next wake
      after the window renames them back. Three windows (22:35 10 min,
      09:27 10 min, 09:53 1 min), PUT/DELETE/deploy during them (reloads
      resumed the window, same DevAddr `260BB081`), `/web_switch.log`
      shows each switch. The switch-back wake still joins Wi-Fi once
      (~920 mA·s): the firmware starts the Web Workflow before `boot.py`
      too. Details: README, Web Workflow on demand.

## 7. 24-hour run

- [x] Joins per day: **0** after the power-on join (2026-11-25/26, USB
      power bank, see below).
- [ ] Battery voltage trend from TTN Storage (needs the LiPo).
- [ ] Decide the default for `settings.toml.example` (step 4 vs step 6).

### Day run 2026-11-25/26 (`deep_sleep`, USB power)

Setup: commit 7f404d4, `LORA_POWER_MODE = "deep_sleep"`,
`LORA_SLEEP_CLOCK_PPM = "12760"`, `CIRCUITPY_WIFI_*` set, power bank on
USB-C, nobody attached. Power-cycled 25.11 13:33, one join (DevAddr
`260B081C`). Report from TTN Storage up to 26.11 13:38:

```bash
python3 tools/uplink_report.py --app <ttn-app-id> \
    --after 2026-11-25T12:30:00Z --anchor-fcnt 3 --ppm 12760
```

- **289 uplinks, fcnt 0–289, one session, no join.** 12 uplinks in every
  hour.
- **One uplink lost: fcnt 275 (26.11 ~12:29).** The board sent it: fcnt
  went on, and the session didn't change, so the uplink succeeded on the E5.
  No gateway forwarded it, though the nearest one heard fcnt 274 and 276 at
  −26 and −29 dBm. That points to the radio link or the gateway, not the
  node.
- **Gaps from fcnt 3** (the first wake on the grid; fcnt 0–2 are the Wi-Fi
  window, and the sleep after it was +9 s): n = 284, mean **299.960 s**,
  median 300.00, standard deviation 0.74, min 297.30, max 302.19.

  ```
  297-298 s    1
  298-299 s   28  ##############
  299-300 s  113  ########################################################
  300-301 s  126  ###############################################################
  301-302 s   15  #######
  302-303 s    1
  ```

- **Phase against an ideal 300 s grid** (arrival − (fcnt 3 + 300 s ×
  periods), one reading per hour; lost uplinks still count as periods):

  | Local time | fcnt | Phase | Chip |
  |---|---|---|---|
  | 25.11 13:49 | 3 | 0.0 s | 28.9 °C |
  | 25.11 16:49 | 39 | −0.6 s | 25.9 °C |
  | 25.11 19:49 | 75 | −3.0 s | 25.9 °C |
  | 25.11 22:49 | 111 | −3.3 s | 25.9 °C |
  | 26.11 01:49 | 147 | −6.5 s | 25.9 °C |
  | 26.11 04:49 | 183 | −6.9 s | 24.9 °C |
  | 26.11 07:49 | 219 | −9.4 s | 25.9 °C |
  | 26.11 10:48 | 255 | −11.8 s | 24.9 °C |
  | 26.11 12:48 | 279 | −13.4 s | 25.9 °C |

  The phase drifts steadily, by −12.4 s over 286 periods (23.8 h), which
  is 299.957 s per period, −0.5 s per hour, −144 ppm. The ±1 s gap jitter
  doesn't add up, because each wake aims at a slot, not at "300 s after the
  last uplink". The jitter itself is the variable time between waking and
  sending (firmware Wi-Fi association, E5 wake).
- **No time-of-day or temperature effect visible:** every local hour
  averaged 299.81–300.14 s, and interval against chip temperature gives
  r = 0.04 over 23.9–28.9 °C. That is a small range; outdoors, re-measure.
- **Sleep clock:** 300 × 1.012760 / 299.957 − 1 = **12906 ppm** fast.
  `"12910"` would centre the grid. Not changed: −12 s per day doesn't matter
  for TTN, and changing settings.toml costs a power-cycle and a join.
- **Airtime:** 14.83 s of uplinks in 24 h, all SF7, plus the one join, out
  of 30 s.

| Version | Mean gap | Drift |
|---|---|---|
| Fixed sleep (night 24/25) | 305.65 s | +68 s/h |
| Grid, no correction (25.11 morning) | 296.22 s | −45 s/h |
| Grid + 12760 ppm, first hour | 299.85 s | −2 s/h |
| Grid + 12760 ppm, 24 h | **299.96 s** | **−0.5 s/h** |

## Open questions this checklist answers

| Question | Step |
|---|---|
| Does `GPIO10` (`ADC_BAT`) sense the battery on the Plus? | 2 — **no**, it floats (2026-11-28); the D3 divider works, calibrated to 2.032 |
| Exact downlink line format on E5 firmware 4.0.11 | 3 — `parse_downlink()` accepts it (step 5, 2026-11-25); raw line not captured |
| Does the E5 stay asleep (no random wakes) with the pull-up? | 4 (current, TTN) — no extra draw seen on USB, 2026-11-24; 7 h with no session loss |
| Deep-sleep current and wake energy | 4, 6 — USB only so far: ~0 mA on a second meter (the 42 mA was the KM003C's own draw); wake 22 s / 0.41 mAh, 4.9 mA average with `CIRCUITPY_WIFI_*` (2026-11-27); 7.4 s / 0.11 mAh, 1.3 mA with `LORA_WIFI_*`, UART fix, RX1 delay 2 s (2026-11-28) |
| Web Workflow without `CIRCUITPY_WIFI_SSID`? | 6 — **no** (2026-11-25); on demand by switching the keys for a window — **yes** (2026-11-27/28) |
| Does the RTC survive deep sleep? How accurate is the sleep clock? | 4, 7 — yes; ~12900 ppm fast (RC oscillator), corrected by `LORA_SLEEP_CLOCK_PPM`: 299.96 s mean over 24 h |
| Does `wifi.radio.enabled = True` + `connect()` restore the Web Workflow? | 5 — **yes** (2026-11-25, with `CIRCUITPY_WIFI_*` set) |
