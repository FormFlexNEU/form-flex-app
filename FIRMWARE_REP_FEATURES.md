# Rep features on the hub: findings and firmware spec

**For:** the FormFlex firmware team (hub: STM32F4 + ESP32-C3)
**From:** software (patient app, backend)
**Date:** 2026-10-19 · **Rep-event layout version:** 1
**Related:** [SRS.md](SRS.md) v0.3 (Appendix C and D), reference code in
[`backend/app/datasource/imu_csv.py`](backend/app/datasource/imu_csv.py) and
[`backend/app/datasource/rep_wire.py`](backend/app/datasource/rep_wire.py)

## Summary

- The hub should turn the raw sensor stream into **one 38-byte rep event per rep** and send it to the phone over BLE. The phone decides faults and scores from those features.
- We built and tested the algorithm in Python on P01's recordings. It finds all 10 reps in the good-form set, scores them all clean, and finds no reps in the standing-still baseline.
- `imu_csv.py` is the **reference implementation**. It runs one sample at a time with constant memory, so it maps directly to C. Section 5 has a C sketch.
- Firmware is done when it matches the reference on the P01 recording (section 6.1) and the
  byte-level test vectors (section 6.2).

Why compute on the hub:
- **Latency.** The patient should see "Good rep" or "Elbow moving" within a second of finishing
  a rep (SRS 3.6). Computing on the hub means the phone receives a result, not a stream to
  process.
- **Link load.** BLE carries 38 bytes every 3 to 5 seconds instead of three continuous 100 Hz
  streams.
- **Robustness.** If the phone briefly drops the connection, the hub can buffer a few small
  events and resend them.

What stays off the hub: **fault thresholds and scoring**. The hub sends measurements, and the
phone and backend apply the rules. Thresholds will change many times as we collect bad-form
data, and that shouldn't require reflashing hubs.

---

## 1. What we received

| File (renamed) | Contents | Duration | Samples |
|---|---|---|---|
| `backend/fixtures/real/P01_baseline.csv` | Standing still, arm hanging straight | 67 s | 6,713 |
| `backend/fixtures/real/P01_good_form.csv` | One set of 10 good-form bicep curls | 56 s | 5,628 |

Columns: `label, t_s`, then for each of `fore`, `bicep` (upper arm), `waist`: `ax, ay, az` in g
and `gx, gy, gz` in deg/s. Then precomputed `fore_tilt, bicep_tilt, waist_tilt, elbow_deg`.

## 2. What we had to do to make it usable

1. **Renamed by participant code and moved out of `app/`.** The originals were named after the
   participant and sat in the application package, so they would have shipped with the code.
   Recordings of real people now live in `backend/fixtures/real/` as `P01_*.csv`.
2. **Fixed the label column.** Every baseline row said `good_form`. They now say `baseline`.
   Nothing else in the files was changed.
3. **Reverse-engineered the derived columns, then stopped using them.** We confirmed exactly
   (mean error 0.00°):
   - `tilt = acos(-ay / |a|)`: the angle between the sensor's y-axis and gravity
   - `elbow_deg = |fore_tilt - bicep_tilt|`

   The reference recomputes these from raw accel, so the math is in code and not hidden in a
   recording script.
4. **Added calibration.** At rest the "elbow" read **13.6°**, not 0°, because the sensors aren't
   mounted perfectly. The baseline gives the rest values every later angle is measured from
   (section 4.1).
5. **Wrote rep segmentation.** The data has no rep markers. Segmentation uses hysteresis on a
   smoothed elbow angle (section 4.3).
6. **Detected missing samples.** The good-form file has four gaps of 20–30 ms: 5 missing samples
   of 5,628 (0.09%). They are counted and reported per rep.
7. **Rewrote the algorithm to stream.** The first version looked ahead and walked back through
   the recording, which a hub can't do. The final version uses only past samples and
   constant memory.

## 3. Findings

### 3.1 The hardware

- **Three sensors, not two.** The waist sensor wasn't in the original plan. It lets us detect
  body lean, which the SRS previously said was impossible.
- **Raw readings only:** 6-axis accel + gyro at **100 Hz**, no orientation (quaternion) output.
  The SRS assumed BNO085 on-chip fusion. *Open question: which IMU is this, and is fused
  orientation available?* (section 8)
- **Clean timing:** the median interval is 10.00 ms, with jitter of 6–14 ms in the baseline.

### 3.2 What good form looks like (P01, after calibration)

| Feature | Range over 10 reps | Default fault threshold |
|---|---|---|
| Peak elbow angle | 127–141° | below 80% of target (104° at a 130° target) |
| Lowest elbow angle | 0–6.7° | above 25° |
| Upper-arm tilt from rest | 5.4–17.2° | above 20° |
| Waist tilt from rest | 1.5–9.7° | above 15° |
| Forearm peak rotation rate | 104–163 °/s | above 250 °/s |
| Rep duration (lift start to bottom) | 3.5–6.1 s | under 1.2 s |

- **The upper arm moves 5–17° even in good form.** Our first guess of a 15° swing threshold
  would have flagged good reps, so the default is 20°. That's the main reason we need
  bad-form recordings.
- **Rest noise is small:** about ±1° for the upper arm and ±0.3° for the waist, with gyro
  under 10 °/s.
- **A 3-second calibration is enough.** Calibrating from any 3 s slice of the baseline lands
  within 1.5° of the full 67 s result.

### 3.3 Limits of accelerometer tilt

- **Direction-blind.** Tilt says how far a limb is from vertical, not which way. Swinging
  forward and flaring outward look the same. That's fine for flagging; patient wording stays
  direction-neutral ("keep your elbow by your side").
- **Planar assumption.** Elbow = difference of two tilts, which assumes the curl stays in one
  vertical plane.
- **Motion error.** Movement acceleration adds to gravity. In P01's data it stayed under 0.04 g
  for 95% of samples (about 2° of error), with a maximum of 0.23 g. Faster reps would be
  worse.

If bad-form testing shows these matter, the fix is gyro fusion (a complementary filter) or
on-chip orientation. **The rep-event format doesn't change either way**, only how the angles
are computed.

---

## 4. Algorithm (what the hub computes)

Constants (all tunable later; keep them in one header):

| Name | Value | Meaning |
|---|---|---|
| `REP_START_DEG` | 55.0 | Smoothed elbow must rise above this for a rep to begin |
| `REP_END_DEG` | 25.0 | ...and fall below this before the rep can end |
| `SMOOTH_N` | 9 | Causal moving-average window (90 ms at 100 Hz) |
| `START_SLACK_DEG` | 2.0 | Rep starts at the last sample within this of the lowest point |

### 4.1 Sensor mounting and calibration

**Mounting:** each sensor's **y-axis runs along the limb**, so `ay ≈ -1 g` when the limb hangs
straight down. For the waist, the y-axis is vertical when standing. Everything below depends on
this.

**Calibration** runs when the phone writes the *calibrate* control command:
1. Collect about **3 s** (300 samples) with the patient standing still, arm hanging straight.
2. **Check that it's valid.** Reject and report failure on the status characteristic if any of
   these hold (suggested limits, from P01's data):
   - for any node, the 95th percentile of gyro magnitude above 30 °/s, or its tilt varying by
     more than 6° (95th minus 5th percentile): the patient moved. Don't reject on the single
     largest gyro sample: someone standing still twitches and breathes, and one spike out of
     300 used to fail most attempts in live testing
     (`backend/app/live/bridge.py` `check_calibration`)
   - upper-arm rest tilt above 30° (the arm isn't hanging)
   - elbow rest angle above 35° (a strap is probably rotated)
3. Store the **median** of each:
   - `elbow_offset`: `|tilt(fore) - tilt(upper)|`
   - `upper_rest_tilt`: `tilt(upper)`
   - `waist_rest_tilt`: `tilt(waist)`, if there's a waist node

   A mean is acceptable if you'd rather avoid the 300-sample buffer, since the stillness
   check removes outliers.

### 4.2 Per sample (every 10 ms)

```
tilt(s)   = degrees(acos(clamp(-s.ay / |s.a|, -1, 1)))
elbow     = max(0, |tilt(fore) - tilt(upper)| - elbow_offset)
upper_dev = |tilt(upper) - upper_rest_tilt|
waist_dev = |tilt(waist) - waist_rest_tilt|          (NaN if there is no waist node)
fore_g    = |gyro(fore)|,  upper_g = |gyro(upper)|   (vector magnitudes, deg/s)
dropped   = gap > 1.5 periods ? round(gap / period) - 1 : 0
smoothed  = mean of the last SMOOTH_N elbow values (fewer at start-up)
```

### 4.3 Rep detection (three-state machine on `smoothed`)

| State | On each sample | Transition |
|---|---|---|
| **IDLE** | Track the lowest `smoothed` since the last rep (`idle_min`). If `smoothed <= idle_min + START_SLACK_DEG`, restart the accumulator at this sample (it's the candidate start). Otherwise add the sample. | `smoothed > REP_START_DEG` → RISING |
| **RISING** | Add the sample. | `smoothed < REP_END_DEG` → FALLING |
| **FALLING** | If `smoothed` is still lower than the previous sample, add it. | Otherwise the **previous sample was the bottom**: emit the rep ending there, go to IDLE with `idle_min` = that bottom, restart the accumulator at the bottom sample, then process the current sample as IDLE would |

The **accumulator** keeps running values only: start time, max and min elbow, max `upper_dev`,
max `waist_dev`, max `fore_g`, max `upper_g`, and the sum of `dropped`. A rep still in progress
when the set stops is not sent.

**Latency:** the 9-sample causal filter delays the angle by about 40 ms, and the end is
detected one sample after the bottom. So the event leaves the hub about 50 ms after the rep
ends, plus BLE delivery.

**Cost:** per sample, 3 square roots + 3 `acosf` + a 9-value sum. Negligible on an M4F.

---

## 5. C sketch

This follows `RepExtractor.push()` in `imu_csv.py` line for line. We compiled it on a desktop
(clang, C11) and ran it on both P01 recordings:
- it finds the same 10 reps and 0 reps on the baseline
- worst differences from the reference are 1 ms, 0.05° and 0.05 °/s
- the struct produces the exact test-vector bytes in section 6.2

It has **not** been built with the hub's toolchain yet.

```c
#include <math.h>
#include <stdbool.h>
#include <stdint.h>

#define REP_START_DEG   55.0f
#define REP_END_DEG     25.0f
#define SMOOTH_N        9
#define START_SLACK_DEG 2.0f
#define RAD2DEG         57.2957795f

typedef struct { float ax, ay, az, gx, gy, gz; } imu_sample_t;   /* g, deg/s */

typedef struct {
    float elbow_offset, upper_rest_tilt, waist_rest_tilt;
    bool  has_waist;
} calib_t;

typedef struct __attribute__((packed)) {
    uint16_t seq;
    uint16_t rep_index;
    uint32_t t_start_ms;
    uint32_t t_end_ms;
    float    peak_elbow_deg;
    float    min_elbow_deg;
    float    upper_arm_tilt_dev_deg;
    float    waist_tilt_dev_deg;          /* NAN when there is no waist node */
    float    forearm_peak_gyro_dps;
    float    upper_arm_peak_gyro_dps;
    uint16_t packets_dropped;
} rep_event_t;
_Static_assert(sizeof(rep_event_t) == 38, "rep event must be 38 bytes");

typedef struct {
    uint32_t t_start_ms;
    float peak, min, upper_dev, waist_dev, fore_g, upper_g;
    uint16_t dropped;
} rep_acc_t;

typedef enum { REP_IDLE, REP_RISING, REP_FALLING } rep_state_t;

typedef struct {
    calib_t     cal;
    uint32_t    set_start_ms, period_ms;      /* period_ms = 10 at 100 Hz */
    float       win[SMOOTH_N];
    uint8_t     win_len, win_pos;
    rep_state_t state;
    rep_acc_t   acc;
    float       idle_min;                     /* init INFINITY */
    bool        have_prev;
    uint32_t    prev_t_ms;
    float       prev_smoothed, prev_elbow, prev_upper, prev_waist, prev_fg, prev_ug;
    uint16_t    rep_index, seq;
} rep_extractor_t;

static float tilt_deg(const imu_sample_t *s) {
    float n = sqrtf(s->ax * s->ax + s->ay * s->ay + s->az * s->az);
    float c = -s->ay / n;
    c = c > 1.0f ? 1.0f : (c < -1.0f ? -1.0f : c);
    return acosf(c) * RAD2DEG;
}

static float gyro_mag(const imu_sample_t *s) {
    return sqrtf(s->gx * s->gx + s->gy * s->gy + s->gz * s->gz);
}

static void acc_reset(rep_acc_t *a, uint32_t t, float e, float u, float w, float fg, float ug) {
    a->t_start_ms = t; a->peak = e; a->min = e; a->upper_dev = u; a->waist_dev = w;
    a->fore_g = fg; a->upper_g = ug; a->dropped = 0;
}

static void acc_add(rep_acc_t *a, float e, float u, float w, float fg, float ug, uint16_t d) {
    a->peak = fmaxf(a->peak, e);
    a->min = fminf(a->min, e);
    a->upper_dev = fmaxf(a->upper_dev, u);
    if (!isnan(w)) a->waist_dev = isnan(a->waist_dev) ? w : fmaxf(a->waist_dev, w);
    a->fore_g = fmaxf(a->fore_g, fg);
    a->upper_g = fmaxf(a->upper_g, ug);
    a->dropped += d;
}

/* Returns true and fills *out when a rep completes. waist may be NULL. */
bool rep_push(rep_extractor_t *x, uint32_t t_ms, const imu_sample_t *fore,
              const imu_sample_t *upper, const imu_sample_t *waist, rep_event_t *out) {
    float ft = tilt_deg(fore), ut = tilt_deg(upper);
    float elbow = fmaxf(0.0f, fabsf(ft - ut) - x->cal.elbow_offset);
    float udev = fabsf(ut - x->cal.upper_rest_tilt);
    float wdev = (waist && x->cal.has_waist) ? fabsf(tilt_deg(waist) - x->cal.waist_rest_tilt) : NAN;
    float fg = gyro_mag(fore), ug = gyro_mag(upper);

    uint16_t dropped = 0;
    if (x->have_prev) {
        uint32_t gap = t_ms - x->prev_t_ms;
        if (2 * gap > 3 * x->period_ms) dropped = (gap + x->period_ms / 2) / x->period_ms - 1;
    }

    x->win[x->win_pos] = elbow;
    x->win_pos = (x->win_pos + 1) % SMOOTH_N;
    if (x->win_len < SMOOTH_N) x->win_len++;
    float sum = 0.0f;
    for (uint8_t i = 0; i < x->win_len; i++) sum += x->win[i];
    float sm = sum / x->win_len;

    bool emitted = false;
    switch (x->state) {
    case REP_IDLE:
        x->idle_min = fminf(x->idle_min, sm);
        if (sm <= x->idle_min + START_SLACK_DEG) acc_reset(&x->acc, t_ms, elbow, udev, wdev, fg, ug);
        else acc_add(&x->acc, elbow, udev, wdev, fg, ug, dropped);
        if (sm > REP_START_DEG) x->state = REP_RISING;
        break;
    case REP_RISING:
        acc_add(&x->acc, elbow, udev, wdev, fg, ug, dropped);
        if (sm < REP_END_DEG) x->state = REP_FALLING;
        break;
    case REP_FALLING:
        if (sm < x->prev_smoothed) {
            acc_add(&x->acc, elbow, udev, wdev, fg, ug, dropped);
        } else {                               /* previous sample was the bottom */
            *out = (rep_event_t){
                .seq = x->seq++, .rep_index = x->rep_index++,
                .t_start_ms = x->acc.t_start_ms - x->set_start_ms,
                .t_end_ms = x->prev_t_ms - x->set_start_ms,
                .peak_elbow_deg = x->acc.peak, .min_elbow_deg = x->acc.min,
                .upper_arm_tilt_dev_deg = x->acc.upper_dev, .waist_tilt_dev_deg = x->acc.waist_dev,
                .forearm_peak_gyro_dps = x->acc.fore_g, .upper_arm_peak_gyro_dps = x->acc.upper_g,
                .packets_dropped = x->acc.dropped,
            };
            emitted = true;
            x->state = REP_IDLE;
            x->idle_min = x->prev_smoothed;
            acc_reset(&x->acc, x->prev_t_ms, x->prev_elbow, x->prev_upper, x->prev_waist,
                      x->prev_fg, x->prev_ug);
            x->idle_min = fminf(x->idle_min, sm);
            if (sm <= x->idle_min + START_SLACK_DEG) acc_reset(&x->acc, t_ms, elbow, udev, wdev, fg, ug);
            else acc_add(&x->acc, elbow, udev, wdev, fg, ug, dropped);
        }
        break;
    }

    x->have_prev = true;
    x->prev_t_ms = t_ms; x->prev_smoothed = sm;
    x->prev_elbow = elbow; x->prev_upper = udev; x->prev_waist = wdev;
    x->prev_fg = fg; x->prev_ug = ug;
    return emitted;
}
```

**On "start set":** zero the extractor:
- state = `REP_IDLE`, `idle_min = INFINITY`, empty smoothing window
- `have_prev = false`, `rep_index = 0`
- `set_start_ms` = the timestamp of the first sample

Keep `seq` running across sets for the life of the connection.

---

## 6. The 38-byte rep event

One BLE notification per rep on the rep-event characteristic. Little-endian, IEEE-754 float32.
The STM32 is little-endian, so the packed struct above can be copied byte for byte.

| Offset | Type | Field | Meaning |
|---|---|---|---|
| 0 | u16 | `seq` | Notification counter for the connection; the phone drops repeats (BLE-SEC-04) |
| 2 | u16 | `rep_index` | 0-based rep number within the set |
| 4 | u32 | `t_start_ms` | Lift start, ms since the set started |
| 8 | u32 | `t_end_ms` | Bottom of the curl, ms since the set started |
| 12 | f32 | `peak_elbow_deg` | Highest elbow angle in the rep (0 = arm straight) |
| 16 | f32 | `min_elbow_deg` | Lowest elbow angle in the rep |
| 20 | f32 | `upper_arm_tilt_dev_deg` | Largest upper-arm tilt change from rest |
| 24 | f32 | `waist_tilt_dev_deg` | Largest waist tilt change from rest; **NaN** if there is no waist node |
| 28 | f32 | `forearm_peak_gyro_dps` | Peak forearm rotation rate |
| 32 | f32 | `upper_arm_peak_gyro_dps` | Peak upper-arm rotation rate |
| 36 | u16 | `packets_dropped` | Samples missing during the rep |

**BLE notes:**
- **MTU:** 38 bytes + 3 bytes of ATT header = **41**. The default MTU of 23 truncates the event,
  so the hub must not send rep events until a larger MTU has been negotiated. iOS normally
  negotiates 185 on its own. The app also requests it.
- **Disconnects:** keep the last ~32 unsent events (32 × 38 = 1.2 KB) and resend them on
  reconnect with their original `seq`. The phone ignores ones it has already seen.
- **No rounding needed.** Send the floats as computed. The reference rounds to 0.1 for
  readability, which is why the acceptance check below has tolerances.

### 6.1 Acceptance test 1: the extractor matches the reference

Run your C extractor over `P01_good_form.csv` on a desktop build: read the CSV and call
`rep_push()` per row. Use these calibration constants, which are the full-baseline medians:

```
elbow_offset    = 13.556158551574216
upper_rest_tilt = 8.839737430152317
waist_rest_tilt = 8.611636241574653
period_ms       = 10
```

Expected output (`backend/tests/test_imu_csv.py::EXPECTED_P01` asserts the Python side):

| rep | t_start_ms | t_end_ms | peak | min | upper dev | waist dev | fore gyro | upper gyro | dropped |
|---|---|---|---|---|---|---|---|---|---|
| 0 | 2930 | 7741 | 141.1 | 0.0 | 7.8 | 1.5 | 136.8 | 54.8 | 5 |
| 1 | 8980 | 15079 | 133.0 | 6.7 | 17.2 | 9.7 | 103.8 | 97.4 | 0 |
| 2 | 16429 | 20790 | 131.7 | 1.3 | 10.0 | 2.2 | 132.4 | 49.6 | 0 |
| 3 | 22139 | 26399 | 133.6 | 1.3 | 9.3 | 3.8 | 119.9 | 38.1 | 0 |
| 4 | 27080 | 31649 | 135.2 | 0.2 | 10.9 | 2.8 | 163.1 | 47.3 | 0 |
| 5 | 32419 | 35989 | 130.9 | 3.7 | 9.3 | 3.8 | 132.4 | 48.2 | 0 |
| 6 | 37029 | 41108 | 126.9 | 4.1 | 6.7 | 4.6 | 134.3 | 72.9 | 0 |
| 7 | 41989 | 46530 | 134.1 | 0.0 | 7.7 | 5.4 | 128.0 | 44.6 | 0 |
| 8 | 47400 | 51279 | 132.3 | 2.5 | 5.4 | 7.3 | 134.0 | 51.2 | 0 |
| 9 | 52220 | 55730 | 134.2 | 0.0 | 13.7 | 5.1 | 132.1 | 60.2 | 0 |

**Pass criteria:**
- exactly 10 reps
- times within ±20 ms
- angles within ±0.5°
- rates within ±1 °/s
- `dropped` exact

Running over `P01_baseline.csv` must produce **0 reps**. Differences beyond tolerance usually
come from the smoothing window start-up, float32 vs float64, or `<` vs `<=` in a comparison.
Compare against the Python state machine.

### 6.2 Acceptance test 2: the encoder matches the bytes

Rep 1 above with `seq = 1` must encode to exactly:

```
01 00 01 00 14 23 00 00 e7 3a 00 00 00 00 05 43 66 66 d6 40 9a 99 89 41
33 33 1b 41 9a 99 cf 42 cd cc c2 42 00 00
```

(base64, as the phone sees it: `AQABABQjAADnOgAAAAAFQ2Zm1kCamYlBMzMbQZqZz0LNzMJCAAA=`)

The same rep without a waist node (`waist_tilt_dev_deg = NAN`) must be:

```
01 00 01 00 14 23 00 00 e7 3a 00 00 00 00 05 43 66 66 d6 40 9a 99 89 41
00 00 c0 7f 9a 99 cf 42 cd cc c2 42 00 00
```

Build the struct from the table values (133.0f, 6.7f, ...) for this test, not from your
extractor's output. The backend encoder (`backend/tests/test_rep_wire.py`) and the app decoder
(`apps/patient/src/device/repWire.test.ts`) are tested against these same bytes.

---

## 7. Other things the firmware needs to provide

| Item | Needed for | Detail |
|---|---|---|
| GATT UUIDs and control opcodes | App connection | The app has placeholders (`apps/patient/src/device/ble.ts`). Proposed opcodes: start set `0x01`, stop set `0x02`, calibrate `0x03`, reset `0x04` |
| Status characteristic encoding | Setup and calibration screens | Per node: forearm, upper arm, waist (disconnected / connecting / connected). Calibration result: ok / failed + reason. Battery. Error codes |
| Device info | Pairing, compatibility | Device ID (registered to a patient), firmware version, **rep-event layout version = 1** |
| Raw recording mode | Collecting tuning data | Stream raw samples over USB serial in the CSV format above. Every new threshold depends on recordings |
| BLE topology | All of the above | The hub is central to **three** nodes and peripheral to the phone (SRS R-19). Please bench-test this |

## 8. Open questions for the firmware team

1. Which IMU is fitted, and is fused orientation (e.g. BNO085 rotation vector) available? It
   would remove the accelerometer-tilt limits in 3.3.
2. Is the y-axis along the limb on every node, and the same way up? The tilt formula assumes
   it.
3. How are the three nodes time-synced at the hub, and is 100 Hz achievable with all three
   connected?
4. Which processor runs the extractor: the STM32F4 (then events go over UART/SPI to the
   ESP32-C3 for BLE) or the ESP32-C3 directly?

## 9. Data we still need

Thresholds are set just above **one** person's good form. To set them properly and check the
faults actually fire, record from **several participants**, each with their own baseline:
- deliberate elbow swing
- elbow flare outward
- half reps (not lifting all the way)
- not lowering all the way
- rushing
- leaning back

Ideally film every set so reps can be labeled. Name files `P02_baseline.csv`,
`P02_swing.csv`, and so on, and add them to `backend/fixtures/real/`.
