"""Feature extraction on real recordings (fixtures/real). These pin down behaviour on actual
hardware data: if the extractor or default thresholds change, these show the effect."""

from pathlib import Path

import pytest

from app.datasource.imu_csv import ImuCsvSource, calibrate, extract_rep_events, load_imu_csv
from app.scoring.config import default_config
from app.scoring.engine import score_session

REAL = Path(__file__).parents[1] / "fixtures/real"


@pytest.fixture(scope="module")
def p01():
    baseline = load_imu_csv(REAL / "P01_baseline.csv")
    cal = calibrate(baseline)
    return baseline, cal, extract_rep_events(load_imu_csv(REAL / "P01_good_form.csv"), cal)


def test_calibration_from_baseline(p01):
    _, cal, _ = p01
    assert cal.elbow_offset_deg == pytest.approx(13.6, abs=0.3)
    assert cal.upper_arm_rest_tilt_deg == pytest.approx(8.8, abs=0.3)
    assert cal.waist_rest_tilt_deg == pytest.approx(8.6, abs=0.3)


def test_standing_still_has_no_reps(p01):
    baseline, cal, _ = p01
    assert extract_rep_events(baseline, cal) == []


def test_good_form_set_has_ten_plausible_reps(p01):
    _, _, events = p01
    assert len(events) == 10
    for e in events:
        assert 120 <= e.peak_elbow_deg <= 150
        assert e.min_elbow_deg < 15
        assert 3000 <= e.t_end_ms - e.t_start_ms <= 7000
        assert e.waist_tilt_dev_deg is not None


def test_good_form_scores_clean_with_default_thresholds(p01):
    """The key regression: defaults must not flag a known good-form set."""
    _, _, events = p01
    s = score_session(events, target_rom_deg=130, cfg=default_config())
    assert s.fault_counts == {}
    assert s.form_score == 100


def test_detects_real_sample_gaps(p01):
    _, _, events = p01
    assert sum(e.packets_dropped for e in events) >= 1  # the recording has 20-30 ms gaps


def test_csv_source_implements_rep_event_source():
    src = ImuCsvSource(REAL / "P01_good_form.csv", REAL / "P01_baseline.csv")
    assert len(src.next_session(5)) == 5


# Expected reference output for P01_good_form.csv, published in FIRMWARE_REP_FEATURES.md as the
# firmware acceptance table. Changing the extractor must be a deliberate update to both.
# (rep, t_start_ms, t_end_ms, peak, min, upper_dev, waist_dev, fore_gyro, upper_gyro, dropped)
EXPECTED_P01 = [
    (0, 2930, 7741, 141.1, 0.0, 7.8, 1.5, 136.8, 54.8, 5),
    (1, 8980, 15079, 133.0, 6.7, 17.2, 9.7, 103.8, 97.4, 0),
    (2, 16429, 20790, 131.7, 1.3, 10.0, 2.2, 132.4, 49.6, 0),
    (3, 22139, 26399, 133.6, 1.3, 9.3, 3.8, 119.9, 38.1, 0),
    (4, 27080, 31649, 135.2, 0.2, 10.9, 2.8, 163.1, 47.3, 0),
    (5, 32419, 35989, 130.9, 3.7, 9.3, 3.8, 132.4, 48.2, 0),
    (6, 37029, 41108, 126.9, 4.1, 6.7, 4.6, 134.3, 72.9, 0),
    (7, 41989, 46530, 134.1, 0.0, 7.7, 5.4, 128.0, 44.6, 0),
    (8, 47400, 51279, 132.3, 2.5, 5.4, 7.3, 134.0, 51.2, 0),
    (9, 52220, 55730, 134.2, 0.0, 13.7, 5.1, 132.1, 60.2, 0),
]


def test_reference_output_is_pinned(p01):
    _, _, events = p01
    got = [
        (
            e.rep_index,
            e.t_start_ms,
            e.t_end_ms,
            e.peak_elbow_deg,
            e.min_elbow_deg,
            e.upper_arm_tilt_dev_deg,
            e.waist_tilt_dev_deg,
            e.forearm_peak_gyro_dps,
            e.upper_arm_peak_gyro_dps,
            e.packets_dropped,
        )
        for e in events
    ]
    assert got == EXPECTED_P01


def test_wire_vector_is_p01_rep1(p01):
    from tests.test_rep_wire import REP1

    _, _, events = p01
    assert events[1].model_copy(update={"seq": 1}) == REP1


def test_blank_cells_from_the_phone_app(tmp_path):
    """Phone recordings leave a board blank where it had no data. Rows without the forearm or
    upper arm are skipped (and counted as dropped); a blank waist is just no waist data."""
    lines = (REAL / "P01_good_form.csv").read_text().splitlines()
    header = lines[0].split(",")
    waist = [i for i, c in enumerate(header) if c.startswith("waist_")]
    bicep = [i for i, c in enumerate(header) if c.startswith("bicep_")]
    out = [lines[0]]
    for n, line in enumerate(lines[1:]):
        v = line.split(",")
        if 1000 <= n < 1300:  # 3 s with no waist data
            for i in waist:
                v[i] = ""
        if 2000 <= n < 2003:  # 30 ms with no upper arm
            for i in bicep:
                v[i] = ""
        out.append(",".join(v))
    blanked = tmp_path / "phone.csv"
    blanked.write_text("\n".join(out) + "\n")

    rec = load_imu_csv(blanked)
    assert len(rec.t_s) == len(lines) - 1 - 3
    cal = calibrate(load_imu_csv(REAL / "P01_baseline.csv"))
    events = extract_rep_events(rec, cal)
    assert len(events) == 10
    assert sum(e.packets_dropped for e in events) >= 3
