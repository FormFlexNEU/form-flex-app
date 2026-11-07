# Live testing with the USB logger

How to see reps in the app and the PT dashboard **while** recording with
`imu_logger_timesync.py`, before the hub firmware exists.

```
3 boards --USB--> imu_logger_timesync.py --writes--> recording.csv
                                                         |
                                     bridge (reads the CSV as it grows, finds reps)
                                        |                            |
                         patient app (Mac only, live reps)    backend --> PT dashboard
```

Your logger is unchanged: keep running it exactly as you do now. The **bridge**
(`backend/app/live/bridge.py`) reads the CSV it writes and does the job the hub firmware will
eventually do: calibrate, detect reps, measure each one. It uses the same code as
`FIRMWARE_REP_FEATURES.md`.

Pick one setup:
- **A. Any laptop, including Windows.** Watch reps in the terminal, and see each finished set
  appear on the PT dashboard. No phone app.
- **B. Mac with Xcode.** Also run the patient app and watch it count reps live.

Either one can also skip the cables and the logger: see [Over Bluetooth](#over-bluetooth).

---

## One-time setup

1. Get access to the private repo `tmehrish/form-flex-app` (ask Tanay), then
   `git clone https://github.com/tmehrish/form-flex-app.git`.
2. Install:
   - **uv** (Python): see https://docs.astral.sh/uv/ ("Installation")
   - **Node.js 22**: https://nodejs.org
3. In the repo folder:
   ```
   cd backend
   cp .env.example .env            # Windows: copy .env.example .env
   uv sync
   uv run python -m app.seed --reset
   cd ..
   npm install
   ```
   GPT tips are off by default (`AI_ENABLED=false` in `backend/.env`). The app uses rule-based
   tips, which is fine for sensor testing.

## Every session: start the servers

Use three terminals, all from the repo folder:

| Terminal | Command | Check |
|---|---|---|
| 1. Backend | `cd backend` then `uv run uvicorn app.main:app` | http://localhost:8000/health shows `"ok":true` |
| 2. Dashboard | `npm run dashboard` | http://localhost:3000 shows 5 patients |
| 3. Bridge | see A or B below | prints `Bridge listening on port 8765` |

Then start **your logger as usual** in a fourth terminal.

---

## A. Any laptop: terminal + dashboard

Terminal 3, pointing at the **folder** your logger saves CSVs into:

```
cd backend
uv run python -m app.live.bridge "C:\path\to\logger\output" --upload
```

The bridge waits for a new .csv to appear in that folder, then follows it.

**What happens:**
1. The bridge prints `Calibrating: stand still...`. The participant stands still, arm hanging
   straight, palm forward, for about 3 seconds after the logger starts.
2. `Calibrated: elbow rest 12.1 deg, ...`, then `Set 1: go (10 reps)`.
3. One line per rep as it finishes, for example:
   ```
   rep  3   4.3s  elbow  1.3-133.6  upper  9.3  waist  3.8  score 100  clean
   rep  4   4.6s  elbow  0.2-135.2  upper 24.1  waist  2.8  score  70  upper_arm_swing
   ```
   Columns: rep duration, elbow range (degrees, 0 = arm straight), upper-arm movement from rest,
   waist movement from rest, score, faults.
4. After 10 reps (or 15 s without a rep), the set is uploaded to the backend. The dashboard
   shows it within 5 seconds: http://localhost:3000 → **Margaret Ellison** → newest session →
   rep breakdown.
5. The next set starts automatically. Press Ctrl+C to stop; a partial set is uploaded.

Options: `--reps 8` (reps per set), `--idle-upload-s 20`, `--port 8765`.

## B. Mac: also run the patient app

Needs Xcode (from the App Store) and CocoaPods (`brew install cocoapods`).

1. **Bridge** in terminal 3, without `--upload`, because the app uploads the set itself:
   ```
   cd backend
   uv run python -m app.live.bridge /path/to/logger/output
   ```
2. **App settings:** copy `apps/patient/.env.example` to `apps/patient/.env` and set:
   ```
   EXPO_PUBLIC_DEVICE_MODE=bridge
   EXPO_PUBLIC_BRIDGE_URL=http://localhost:8765
   ```
   If the boards are plugged into a different laptop than the Mac, run the bridge on that
   laptop and use its IP address instead, e.g. `http://192.168.1.23:8765`. Both machines must
   be on the same network. Campus Wi-Fi often blocks laptop-to-laptop traffic, so use a phone
   hotspot if the app can't reach it.
3. **Build and open the app** (the first build takes 5–10 minutes):
   ```
   cd apps/patient
   npx expo run:ios
   ```
4. In the app: **Start session** → setup screens (first time only) → **I'm ready**. That
   triggers a fresh 3-second calibration, so stand still. The set then starts. Reps appear live,
   the results screen shows when the set ends, and the set uploads to the dashboard.

---

## Over Bluetooth

The bridge can talk to the boards itself over Bluetooth, so no USB cables and no logger:

```
3 boards --BLE--> bridge --> patient app / backend --> PT dashboard
```

1. **Flash the boards once** with the BLE version of `imu_usb_timesync.ino` from
   form-flex-firmware (needs the **NimBLE-Arduino** 2.x library; see its README). Each board
   then advertises as `FormFlex-fore`, `FormFlex-bicep` or `FormFlex-waist`. It still works over
   USB too.
2. **Power the boards** from batteries or any USB charger, and make sure no other laptop is
   connected to them (a board takes one connection at a time).
3. **Run the bridge with `--ble`** instead of a folder, in terminal 3. Don't run the logger.
   ```
   cd backend
   uv run python -m app.live.bridge --ble --upload                  # setup A
   uv run python -m app.live.bridge --ble                           # setup B (the app uploads)
   ```
   It scans, connects to the three boards one at a time, syncs their clocks (about 2 s), then
   prints `Calibrating: stand still...`. Everything after that is the same as above.
4. **To keep the recording**, add `--save recordings/P02_swing.csv`. It writes the same CSV
   format as the logger.

On a Mac, the first time, allow your terminal app under System Settings > Privacy & Security >
Bluetooth. Over Bluetooth the clock sync is a few ms instead of under 1 ms, which is plenty for
reps. If a board drops out, the bridge prints a message and reconnects by itself; the rows from
the gap are left out rather than guessed.

---

## C. Record on the phone (no laptop)

The patient app can talk to the three boards itself: it syncs their clocks, lines their data up
on one 100 Hz timeline, saves the raw data as a CSV (same columns as the logger; a board's cells
are left blank where it had no data), and counts reps from it. Code: `apps/patient/src/sensors`.

1. Flash the boards with the Bluetooth sketch (see "Over Bluetooth" above). Make sure no laptop
   is connected to them; a board takes one connection at a time.
2. In `apps/patient/.env`: `EXPO_PUBLIC_DEVICE_MODE=sensors`. Build to a plugged-in iPhone
   (Developer Mode on): `cd apps/patient && npx expo run:ios --device`.
3. In the app: **Record data** on the home screen. Each sensor shows ✓ / ✗ and its samples per
   second. Type a label, **Start recording**, stand still 3 s (calibration), then curl.
4. Get the CSVs: **Share CSV** (AirDrop), the Files app (On My iPhone › FormFlex), Finder with
   the phone plugged in, or `apps/patient/scripts/pull-recordings.sh <folder>`.

**Developer mode** (switch at the bottom of the home screen): skip calibration (reps counted
with P01's rest angles), save each Start-session set's raw CSV, rename recordings.

**Building with Xcode 27 / the iOS 27 SDK** needs two fixes in the generated `ios/` folder
(gitignored, so redo them after `expo prebuild`): (1) the app must use the UIScene lifecycle or
iOS stops it at launch: add a `SceneDelegate` that starts React Native and a
`UIApplicationSceneManifest` in `Info.plist`; (2) Xcode rejects pod targets below iOS 15: in the
Podfile's `post_install`, raise every target's `IPHONEOS_DEPLOYMENT_TARGET` to 15.1.

---

## Rehearse without the boards

This replays a real recording into a CSV at real speed, as if the logger were running:

```
cd backend
uv run python -m app.live.bridge rehearsal/ --upload            # terminal 3
uv run python -m app.live.fake_logger rehearsal/test.csv         # another terminal
```

Add `--speed 2` to the fake logger to go twice as fast.

---

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Bridge stuck on `Waiting for a new .csv` | Wrong folder, or the logger hasn't created its file yet. Point the bridge at the folder the logger writes into, or give it the exact .csv path. |
| Bridge says `Following ...` but never calibrates | The logger is buffering and not writing rows yet. Add `f.flush()` after each row it writes. |
| `Calibration failed: moved during calibration` | The participant moved in the first 3 s. Hold still; it retries automatically. |
| `upper arm not hanging straight` / `check strap rotation` | Sensor rotated or arm not hanging. Each sensor's y-axis must run along the limb. |
| No reps detected while curling | Check `elbow` values in the calibration line. If the elbow never rises above about 55°, the forearm or upper-arm board may be on the wrong limb segment or mounted sideways. |
| `Upload failed` | The backend (terminal 1) isn't running. |
| `--ble`: `not found yet: [...]` | That board is off, not flashed with the BLE sketch, or connected to another laptop (or to `imu_logger_timesync.py --ble`). Only one program can hold the boards at a time. |
| `--ble`: `Bluetooth isn't available` | Bluetooth is off, or the terminal app isn't allowed under Privacy & Security > Bluetooth. |
| App says it can't reach the bridge | Wrong `EXPO_PUBLIC_BRIDGE_URL`, the bridge isn't running, or the network blocks it (try a hotspot). Restart `npx expo start --dev-client` after changing `.env`. |
| Dashboard doesn't change | It refreshes every 5 s. Sets upload as patient **Margaret Ellison** (`dev:patient-demo`). |

## Saving recordings for later

The thresholds are still guesses based on one person's good form. The most useful thing to
record is **deliberate bad form**: elbow swing, flaring out, half reps, not lowering all the
way, rushing, leaning back. Film each set if you can, so reps can be labeled.

- Name files by participant code, never by name: `P02_baseline.csv`, `P02_swing.csv`.
- Record a baseline (about a minute standing still) for each participant and each time the
  straps are put back on.
- Put them in `backend/fixtures/real/` and add a line to its `README.md`.
