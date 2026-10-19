# Replay fixtures

- `replay_sample.jsonl`: **synthetic** rep events from `MockSource`, read by `ReplaySource`.
  One rep event per line plus a `session` key that groups reps into sets.
- `real/`: raw IMU recordings from the hardware, read by `ImuCsvSource`
  (`app/datasource/imu_csv.py`). See `real/README.md`.

Keep real and synthetic fixtures separate (SRS 5.3).
