"""The bridge's calibration check on real recordings (fixtures/real)."""

from pathlib import Path

import numpy as np
import pytest

from app.datasource.imu_csv import ImuRecording, calibrate, load_imu_csv
from app.live.bridge import CALIBRATION_SAMPLES, check_calibration

REAL = Path(__file__).parents[1] / "fixtures/real"


def window(rec: ImuRecording, start: int, n: int = CALIBRATION_SAMPLES) -> ImuRecording:
    sl = slice(start, start + n)
    return ImuRecording(
        t_s=rec.t_s[sl],
        acc={k: v[sl] for k, v in rec.acc.items()},
        gyro={k: v[sl].copy() for k, v in rec.gyro.items()},
    )


@pytest.fixture(scope="module")
def baseline():
    return load_imu_csv(REAL / "P01_baseline.csv")


def test_standing_still_passes(baseline):
    for start in range(100, len(baseline.t_s) - CALIBRATION_SAMPLES, 1000):
        w = window(baseline, start)
        assert check_calibration(w, calibrate(w)) is None


def test_a_brief_twitch_still_passes(baseline):
    """One sample well over the old 25 deg/s limit (it used to fail the whole window)."""
    w = window(baseline, 1000)
    w.gyro["upper_arm"][150] = [0.0, 0.0, 60.0]
    assert check_calibration(w, calibrate(w)) is None


def test_curling_fails():
    session = load_imu_csv(REAL / "P01_good_form.csv")
    elbow_motion = [
        start
        for start in range(0, len(session.t_s) - CALIBRATION_SAMPLES, 100)
        if np.ptp(session.acc["forearm"][start : start + CALIBRATION_SAMPLES, 1]) > 0.5
    ]
    assert elbow_motion
    for start in elbow_motion:
        w = window(session, start)
        problem = check_calibration(w, calibrate(w))
        assert problem is not None and problem.startswith("moved during calibration")
