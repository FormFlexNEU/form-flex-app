from datetime import UTC, datetime, timedelta

import pytest

from app.scoring.config import default_config
from app.scoring.metrics import (
    AttentionReason,
    SessionPoint,
    Trend,
    adherence,
    attention_reasons,
    most_common_fault,
    trend,
)

CFG = default_config()
NOW = datetime(2026, 10, 8, 12, tzinfo=UTC)


def pt(days_ago: float, score: float = 90, faults=()) -> SessionPoint:
    return SessionPoint(NOW - timedelta(days=days_ago), score, list(faults))


def test_adherence_counts_window_and_caps():
    times = [NOW - timedelta(days=d) for d in (0, 1, 2, 10)]
    assert adherence(times, 5, 7, NOW) == pytest.approx(3 / 5)
    assert adherence([NOW] * 9, 5, 7, NOW) == 1.0


def test_trend_compares_recent_to_prior_window():
    improving = [pt(10, 60), pt(9, 60), pt(2, 80), pt(1, 80)]
    assert trend(improving, NOW, CFG)[0] == Trend.IMPROVING
    assert trend([pt(10, 80), pt(1, 60)], NOW, CFG)[0] == Trend.DECLINING
    assert trend([pt(10, 80), pt(1, 81)], NOW, CFG)[0] == Trend.STEADY
    assert trend([pt(1, 80)], NOW, CFG)[0] == Trend.STEADY  # no prior data


def test_most_common_fault():
    pts = [pt(1, faults=["too_fast", "incomplete_rom"]), pt(2, faults=["incomplete_rom"])]
    assert most_common_fault(pts) == "incomplete_rom"
    assert most_common_fault([pt(1)]) is None


def test_healthy_patient_not_flagged():
    pts = [pt(d, 90) for d in range(0, 7)]
    assert attention_reasons(pts, 1.0, NOW, CFG) == []


def test_each_attention_rule_fires():
    assert AttentionReason.LOW_ADHERENCE in attention_reasons([pt(0)], 0.2, NOW, CFG)
    assert AttentionReason.LOW_SCORE in attention_reasons(
        [pt(2, 50), pt(1, 55), pt(0, 60)], 1.0, NOW, CFG
    )
    assert AttentionReason.INACTIVE in attention_reasons([pt(6)], 1.0, NOW, CFG)
    assert AttentionReason.INACTIVE in attention_reasons([], 1.0, NOW, CFG)
    assert AttentionReason.DECLINING in attention_reasons(
        [pt(2, 95), pt(1, 90), pt(0, 85)], 1.0, NOW, CFG
    )
