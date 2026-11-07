"""Pretend to be imu_logger_timesync.py: write a recording into a new CSV at real speed.

For rehearsing the live setup without the boards. Writes ~3 s of a baseline (for the bridge's
calibration), then the session rows, re-timed so t_s is continuous and flushed row by row.

Run from backend/:
    uv run python -m app.live.fake_logger out/demo.csv
    uv run python -m app.live.fake_logger out/demo.csv --speed 2
"""

import argparse
import csv
import time
from pathlib import Path

REAL = Path(__file__).parents[2] / "fixtures/real"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("out", type=Path, help="CSV to write (the bridge follows this)")
    ap.add_argument("--baseline", type=Path, default=REAL / "P01_baseline.csv")
    ap.add_argument("--session", type=Path, default=REAL / "P01_good_form.csv")
    ap.add_argument("--speed", type=float, default=1.0, help="2 = twice real time")
    ap.add_argument("--still-seconds", type=float, default=4.0)
    args = ap.parse_args()

    with open(args.baseline, newline="") as f:
        base = list(csv.DictReader(f))
    with open(args.session, newline="") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames
        session = list(reader)

    rows = base[30 : 30 + int(args.still_seconds * 100)] + session  # skip the first 0.3 s
    args.out.parent.mkdir(parents=True, exist_ok=True)
    print(f"Writing {len(rows)} rows to {args.out} at {args.speed}x ...")

    t_out, prev_src, label_prev = 0.0, None, None
    start = time.monotonic()
    with open(args.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=header)
        w.writeheader()
        f.flush()
        for row in rows:
            src = float(row["t_s"])
            if prev_src is not None and row["label"] == label_prev:
                t_out += src - prev_src
            elif prev_src is not None:
                t_out += 0.01  # stitch baseline -> session
            prev_src, label_prev = src, row["label"]
            delay = start + t_out / args.speed - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            w.writerow({**row, "t_s": f"{t_out:.4f}"})
            f.flush()
    print("Done.")


if __name__ == "__main__":
    main()
