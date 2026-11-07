"""Raw IMU recording -> per-rep events.

Reads the hardware team's CSV format (one row per sample, 100 Hz):
    label, t_s, {fore,bicep,waist}_{ax,ay,az} [g], {fore,bicep,waist}_{gx,gy,gz} [deg/s], ...
"bicep" is the upper-arm sensor. The waist sensor is optional. Any precomputed tilt/elbow
columns are ignored; everything is derived from raw accel and gyro so the math lives here.
Blank cells mean that board had no data at that moment (the phone app's recordings leave a board
blank across gaps it can't bridge): rows missing the forearm or upper arm are skipped (the
extractor counts the time gap as dropped samples), and a blank waist reads as no waist data.

This is the reference implementation of what the hub (or phone) must compute per rep. It runs
on recordings now, so thresholds can be tuned in Python before anything goes into firmware.

Method (accel-only tilt, matches the team's current derived columns):
    tilt     = angle between the sensor's y-axis and gravity = acos(-ay / |a|)
    elbow    = |forearm tilt - upper-arm tilt| - rest offset  (assumes curl in one vertical plane)
Calibration comes from a baseline recording: standing still, arm hanging straight.
"""

import csv
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from app.schemas import RepEvent

SENSORS = {"forearm": "fore", "upper_arm": "bicep", "waist": "waist"}


@dataclass(frozen=True)
class ImuRecording:
    t_s: np.ndarray
    acc: dict[str, np.ndarray]  # sensor -> (n, 3) in g
    gyro: dict[str, np.ndarray]  # sensor -> (n, 3) in deg/s

    @property
    def has_waist(self) -> bool:
        return "waist" in self.acc

    @property
    def sample_period_s(self) -> float:
        return float(np.median(np.diff(self.t_s)))


@dataclass(frozen=True)
class Calibration:
    """Rest pose from a baseline recording (arm hanging straight, standing still)."""

    elbow_offset_deg: float
    upper_arm_rest_tilt_deg: float
    waist_rest_tilt_deg: float | None


def load_imu_csv(path: str | Path) -> ImuRecording:
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError(f"{path}: no samples")

    arm_cols = [f"{p}_{k}{x}" for p in ("fore", "bicep") for k in "ag" for x in "xyz"]
    rows = [r for r in rows if all(r.get(c, "") != "" for c in arm_cols)]
    if not rows:
        raise ValueError(f"{path}: no samples with both the forearm and upper arm")

    def col(name: str) -> np.ndarray:
        return np.array([float(r[name]) if r[name] != "" else np.nan for r in rows])

    acc, gyro = {}, {}
    for sensor, prefix in SENSORS.items():
        if f"{prefix}_ax" not in rows[0]:
            if sensor == "waist":
                continue
            raise ValueError(f"{path}: missing {prefix}_* columns")
        acc[sensor] = np.stack([col(f"{prefix}_a{x}") for x in "xyz"], axis=1)
        gyro[sensor] = np.stack([col(f"{prefix}_g{x}") for x in "xyz"], axis=1)
    return ImuRecording(t_s=col("t_s"), acc=acc, gyro=gyro)


def tilt_deg(acc: np.ndarray) -> np.ndarray:
    """Angle of the sensor's y-axis from vertical, from accel only. 0 = limb hanging down."""
    norm = np.linalg.norm(acc, axis=1)
    return np.degrees(np.arccos(np.clip(-acc[:, 1] / norm, -1.0, 1.0)))


def raw_elbow_deg(rec: ImuRecording) -> np.ndarray:
    return np.abs(tilt_deg(rec.acc["forearm"]) - tilt_deg(rec.acc["upper_arm"]))


def calibrate(baseline: ImuRecording) -> Calibration:
    return Calibration(
        elbow_offset_deg=float(np.median(raw_elbow_deg(baseline))),
        upper_arm_rest_tilt_deg=float(np.median(tilt_deg(baseline.acc["upper_arm"]))),
        waist_rest_tilt_deg=float(np.nanmedian(tilt_deg(baseline.acc["waist"])))
        if baseline.has_waist and not np.isnan(baseline.acc["waist"]).all()
        else None,
    )


def elbow_deg(rec: ImuRecording, cal: Calibration) -> np.ndarray:
    return np.clip(raw_elbow_deg(rec) - cal.elbow_offset_deg, 0.0, None)


# ---- Streaming rep extraction ---------------------------------------------------------------
#
# Written sample-by-sample with O(1) state so it ports directly to the hub firmware (C on the
# STM32). Everything below uses only past samples: no look-ahead, no buffers beyond the
# smoothing window. See FIRMWARE_REP_FEATURES.md for the C-side contract.

REP_START_DEG = 55.0  # smoothed elbow must rise above this for a rep to begin
REP_END_DEG = 25.0  # ...and fall below this before the rep can end
SMOOTH_SAMPLES = 9  # causal moving average, 90 ms at 100 Hz
START_SLACK_DEG = 2.0  # rep starts at the last sample within this of the lowest point


@dataclass
class _RepAccumulator:
    """Running per-rep features. Reset at each new candidate start (O(1) memory)."""

    t_start_s: float = 0.0
    peak_elbow: float = 0.0
    min_elbow: float = 0.0
    upper_dev: float = 0.0
    waist_dev: float | None = None
    fore_gyro: float = 0.0
    upper_gyro: float = 0.0
    dropped: int = 0

    def reset(
        self, t: float, elbow: float, upper: float, waist: float | None, fg: float, ug: float
    ):
        self.t_start_s, self.peak_elbow, self.min_elbow = t, elbow, elbow
        self.upper_dev, self.waist_dev = upper, waist
        self.fore_gyro, self.upper_gyro, self.dropped = fg, ug, 0

    def add(
        self, elbow: float, upper: float, waist: float | None, fg: float, ug: float, dropped: int
    ):
        self.peak_elbow = max(self.peak_elbow, elbow)
        self.min_elbow = min(self.min_elbow, elbow)
        self.upper_dev = max(self.upper_dev, upper)
        if waist is not None:
            self.waist_dev = waist if self.waist_dev is None else max(self.waist_dev, waist)
        self.fore_gyro = max(self.fore_gyro, fg)
        self.upper_gyro = max(self.upper_gyro, ug)
        self.dropped += dropped


class RepExtractor:
    """Feed one sample at a time; returns a RepEvent when a rep completes.

    State machine on the smoothed elbow angle:
      IDLE    track the lowest smoothed angle since the last rep. Every sample within
              START_SLACK_DEG of it becomes the new candidate start (the accumulator restarts
              there), so the rep begins when the lift begins, not partway through the pause.
              Rising above REP_START_DEG -> RISING.
      RISING  accumulate. Falling below REP_END_DEG -> FALLING.
      FALLING accumulate while the angle keeps falling. The first sample that is not lower ends
              the rep at the previous sample (the bottom of the curl) and emits it.
    A rep still in progress when the recording ends is never emitted.
    """

    def __init__(self, cal: Calibration, sample_period_s: float = 0.01, set_start_s: float = 0.0):
        self.cal = cal
        self.period = sample_period_s
        self.set_start_s = set_start_s
        self.window: list[float] = []
        self.state = "IDLE"
        self.acc = _RepAccumulator()
        self.idle_min = float("inf")
        self.prev_smoothed: float | None = None
        self.prev_t: float | None = None
        self.prev_features: tuple | None = None  # last sample, so the rep can end on it
        self.rep_index = 0

    def push(
        self, t: float, fore_acc, upper_acc, waist_acc, fore_gyro, upper_gyro
    ) -> RepEvent | None:
        # Per-sample features
        fore_tilt = _tilt1(fore_acc)
        upper_tilt = _tilt1(upper_acc)
        elbow = max(0.0, abs(fore_tilt - upper_tilt) - self.cal.elbow_offset_deg)
        upper = abs(upper_tilt - self.cal.upper_arm_rest_tilt_deg)
        waist = (
            abs(_tilt1(waist_acc) - self.cal.waist_rest_tilt_deg)
            if waist_acc is not None
            and not math.isnan(waist_acc[0])  # blank in the CSV: no waist data this sample
            and self.cal.waist_rest_tilt_deg is not None
            else None
        )
        fg, ug = _norm1(fore_gyro), _norm1(upper_gyro)

        dropped = 0
        if self.prev_t is not None:
            gap = t - self.prev_t
            if gap > 1.5 * self.period:
                dropped = round(gap / self.period) - 1

        self.window.append(elbow)
        if len(self.window) > SMOOTH_SAMPLES:
            self.window.pop(0)
        smoothed = sum(self.window) / len(self.window)

        event = None
        if self.state == "IDLE":
            self.idle_min = min(self.idle_min, smoothed)
            if smoothed <= self.idle_min + START_SLACK_DEG:
                self.acc.reset(t, elbow, upper, waist, fg, ug)
            else:
                self.acc.add(elbow, upper, waist, fg, ug, dropped)
            if smoothed > REP_START_DEG:
                self.state = "RISING"
        elif self.state == "RISING":
            self.acc.add(elbow, upper, waist, fg, ug, dropped)
            if smoothed < REP_END_DEG:
                self.state = "FALLING"
        elif self.state == "FALLING":
            if self.prev_smoothed is not None and smoothed < self.prev_smoothed:
                self.acc.add(elbow, upper, waist, fg, ug, dropped)
            else:
                # Previous sample was the bottom: emit, then start looking for the next rep there.
                event = self._emit(t_end=self.prev_t)
                self.state = "IDLE"
                self.idle_min = self.prev_smoothed
                self.acc.reset(self.prev_t, *self.prev_features)
                self.idle_min = min(self.idle_min, smoothed)
                if smoothed <= self.idle_min + START_SLACK_DEG:
                    self.acc.reset(t, elbow, upper, waist, fg, ug)
                else:
                    self.acc.add(elbow, upper, waist, fg, ug, dropped)

        self.prev_smoothed, self.prev_t = smoothed, t
        self.prev_features = (elbow, upper, waist, fg, ug)
        return event

    def _emit(self, t_end: float) -> RepEvent:
        a = self.acc
        ev = RepEvent(
            rep_index=self.rep_index,
            t_start_ms=round((a.t_start_s - self.set_start_s) * 1000),
            t_end_ms=round((t_end - self.set_start_s) * 1000),
            peak_elbow_deg=round(a.peak_elbow, 1),
            min_elbow_deg=round(a.min_elbow, 1),
            upper_arm_tilt_dev_deg=round(a.upper_dev, 1),
            waist_tilt_dev_deg=None if a.waist_dev is None else round(a.waist_dev, 1),
            forearm_peak_gyro_dps=round(a.fore_gyro, 1),
            upper_arm_peak_gyro_dps=round(a.upper_gyro, 1),
            packets_dropped=a.dropped,
            seq=self.rep_index,
        )
        self.rep_index += 1
        return ev


def _tilt1(a) -> float:
    ax, ay, az = a
    norm = math.sqrt(ax * ax + ay * ay + az * az)
    return math.degrees(math.acos(max(-1.0, min(1.0, -ay / norm))))


def _norm1(v) -> float:
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def extract_rep_events(rec: ImuRecording, cal: Calibration) -> list[RepEvent]:
    """Run the streaming extractor over a whole recording."""
    ex = RepExtractor(cal, sample_period_s=rec.sample_period_s, set_start_s=float(rec.t_s[0]))
    waist = rec.acc.get("waist")
    events = []
    for i in range(len(rec.t_s)):
        ev = ex.push(
            float(rec.t_s[i]),
            rec.acc["forearm"][i],
            rec.acc["upper_arm"][i],
            waist[i] if waist is not None else None,
            rec.gyro["forearm"][i],
            rec.gyro["upper_arm"][i],
        )
        if ev is not None:
            events.append(ev)
    return events


class ImuCsvSource:
    """RepEventSource over a recorded set plus its baseline (DATA_SOURCE=replay, *.csv)."""

    name = "replay"

    def __init__(self, session_path: str | Path, baseline_path: str | Path):
        self.calibration = calibrate(load_imu_csv(baseline_path))
        self.events = extract_rep_events(load_imu_csv(session_path), self.calibration)

    def next_session(self, reps: int) -> list[RepEvent]:
        return self.events[:reps]
