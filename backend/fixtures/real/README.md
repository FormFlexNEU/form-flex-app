# Real recordings

Recordings of real people. Treat as personal data: participant codes only (no names in file
names or contents), keep out of `app/`, don't share outside the team.

| File | Participant | What | Duration | Notes |
|---|---|---|---|---|
| `P01_baseline.csv` | P01 | Standing still, arm hanging straight (calibration pose) | 67 s | Rows relabeled from `good_form` to `baseline` |
| `P01_good_form.csv` | P01 | One set of 10 good-form bicep curls | 56 s | 5 samples missing (four 20–30 ms gaps) |

## Format

100 Hz, one row per sample. Columns:

- `label`, `t_s` (seconds from start)
- `{fore,bicep,waist}_{ax,ay,az}`: acceleration in g. `bicep` is the upper-arm sensor.
- `{fore,bicep,waist}_{gx,gy,gz}`: angular rate in deg/s
- `*_tilt`, `elbow_deg`: precomputed by the recording script. **Ignored** by
  `app/datasource/imu_csv.py`, which recomputes them from raw accel:
  `tilt = acos(-ay / |a|)`, `elbow = |fore_tilt - bicep_tilt|`.

## What P01 good form looks like (after calibration)

Per rep, from `imu_csv.extract_rep_events`:

| Feature | Range over 10 reps | Default fault threshold |
|---|---|---|
| Peak elbow angle | 127–141° | < 80% of target (104° at 130°) |
| Min elbow angle | 0–6.7° | > 25° |
| Upper-arm tilt from rest | 5.4–17.2° | > 20° |
| Waist tilt from rest | 1.5–9.7° | > 15° |
| Forearm peak gyro | 104–163 °/s | > 250 °/s |
| Rep duration (lift start to bottom) | 3.5–6.1 s | < 1.2 s |

Thresholds sit just above the good-form range. They are provisional until there are
deliberate bad-form recordings (swing, flare, half reps, rushing, leaning) from several people,
ideally with video for labels.

## Adding recordings

Name files `P<nn>_<what>.csv` (`P02_baseline.csv`, `P02_swing.csv`, ...). Every session file
needs a baseline from the same person and sensor placement. Set `label` per row to what was
performed. Then add a row above and a test in `tests/test_imu_csv.py`.
