import json
from pathlib import Path

import pytest

from app.datasource import MockSource
from app.schemas import RepEvent
from app.scoring.config import DEFAULTS_PATH, default_config
from app.scoring.engine import Fault, score_rep, score_session

CFG = default_config()
TARGET = 130.0


def rep(i=0, **kw) -> RepEvent:
    """A clean rep with values typical of P01's good-form recording."""
    base = dict(
        rep_index=i,
        t_start_ms=i * 4200,
        t_end_ms=i * 4200 + 4000,
        peak_elbow_deg=133.0,
        min_elbow_deg=2.0,
        upper_arm_tilt_dev_deg=9.0,
        waist_tilt_dev_deg=4.0,
        forearm_peak_gyro_dps=130.0,
        upper_arm_peak_gyro_dps=50.0,
    )
    return RepEvent(**{**base, **kw})


def test_good_rep_is_clean():
    r = score_rep(rep(), TARGET, CFG)
    assert r.faults == [] and r.score == 100


@pytest.mark.parametrize(
    "kw, fault",
    [
        ({"upper_arm_tilt_dev_deg": 28.0}, Fault.UPPER_ARM_SWING),
        ({"peak_elbow_deg": 90.0}, Fault.INCOMPLETE_ROM),
        ({"min_elbow_deg": 40.0}, Fault.INCOMPLETE_EXTENSION),
        ({"t_end_ms": 800}, Fault.TOO_FAST),
        ({"forearm_peak_gyro_dps": 320.0}, Fault.TOO_FAST),
        ({"waist_tilt_dev_deg": 22.0}, Fault.BODY_LEAN),
    ],
)
def test_single_faults(kw, fault):
    r = score_rep(rep(**kw), TARGET, CFG)
    assert r.faults == [fault]
    assert r.score < 100


def test_no_waist_sensor_means_no_lean_check():
    assert score_rep(rep(waist_tilt_dev_deg=None), TARGET, CFG).faults == []


def test_score_floors_at_zero():
    cfg = CFG.with_overrides({"weight_upper_arm_swing": 80, "weight_incomplete_rom": 80})
    r = score_rep(rep(upper_arm_tilt_dev_deg=40, peak_elbow_deg=50), TARGET, cfg)
    assert r.score == 0


def test_rom_pct_uses_target():
    assert score_rep(rep(peak_elbow_deg=65), TARGET, CFG).rom_pct == pytest.approx(0.5)


def test_session_aggregates_and_reports_gaps():
    events = [rep(0), rep(1, upper_arm_tilt_dev_deg=30), rep(3, packets_dropped=2)]
    s = score_session(events, TARGET, CFG)
    assert s.reps_completed == 3
    assert s.form_score == pytest.approx((100 + 70 + 100) / 3)
    assert s.missing_rep_indices == [2]
    assert s.packets_dropped == 2
    assert s.most_common_fault == Fault.UPPER_ARM_SWING


def test_mock_personas_produce_expected_faults():
    good = score_session(MockSource("good", seed=1).next_session(10), TARGET, CFG)
    flare = score_session(MockSource("elbow_flare", seed=1).next_session(15), TARGET, CFG)
    lean = score_session(MockSource("leaning", seed=1).next_session(15), TARGET, CFG)
    assert good.form_score > flare.form_score
    assert flare.fault_counts.get(Fault.UPPER_ARM_SWING, 0) > 0
    assert lean.fault_counts.get(Fault.BODY_LEAN, 0) > 0


def test_patient_app_scoring_defaults_match_backend():
    """The app scores locally for instant results; its copy of the defaults must not drift."""
    app_copy = Path(__file__).parents[2] / "apps/patient/src/scoring/scoringDefaults.json"
    if not app_copy.exists():
        pytest.skip("patient app not present")
    assert json.loads(app_copy.read_text()) == json.loads(DEFAULTS_PATH.read_text())
