"""Patient- and caseload-level metrics (FR-B-06, Appendix D): adherence, trend, most common
fault, and needs-attention flags. Pure functions over plain values.
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from app.scoring.config import ScoringConfig


class Trend(StrEnum):
    IMPROVING = "improving"
    STEADY = "steady"
    DECLINING = "declining"


class AttentionReason(StrEnum):
    LOW_ADHERENCE = "low_adherence"
    LOW_SCORE = "low_score"
    INACTIVE = "inactive"
    DECLINING = "declining"


ATTENTION_LABELS: dict[AttentionReason, str] = {
    AttentionReason.LOW_ADHERENCE: "Missing sessions",
    AttentionReason.LOW_SCORE: "Low form score",
    AttentionReason.INACTIVE: "No recent session",
    AttentionReason.DECLINING: "Form declining",
}


@dataclass(frozen=True)
class SessionPoint:
    """Minimal view of a session for metric calculations."""

    started_at: datetime
    form_score: float
    faults: list[str]  # one entry per faulty rep fault, e.g. ["upper_arm_swing", ...]


def adherence(
    session_times: Iterable[datetime],
    sessions_per_week: int,
    window_days: int,
    now: datetime,
) -> float:
    """sessions_completed / sessions_prescribed over the window, capped at 1.0."""
    start = now - timedelta(days=window_days)
    completed = sum(1 for t in session_times if start <= t <= now)
    prescribed = sessions_per_week * window_days / 7
    if prescribed <= 0:
        return 1.0
    return min(1.0, completed / prescribed)


def trend(points: Sequence[SessionPoint], now: datetime, cfg: ScoringConfig) -> tuple[Trend, float]:
    """Percent change in mean score, recent window vs the window before it."""
    w = timedelta(days=cfg.adherence_window_days)
    recent = [p.form_score for p in points if now - w <= p.started_at <= now]
    prior = [p.form_score for p in points if now - 2 * w <= p.started_at < now - w]
    if not recent or not prior:
        return Trend.STEADY, 0.0
    prior_mean = sum(prior) / len(prior)
    if prior_mean == 0:
        return Trend.STEADY, 0.0
    pct = (sum(recent) / len(recent) - prior_mean) / prior_mean * 100
    if pct > cfg.trend_steady_band_pct:
        return Trend.IMPROVING, pct
    if pct < -cfg.trend_steady_band_pct:
        return Trend.DECLINING, pct
    return Trend.STEADY, pct


def most_common_fault(points: Iterable[SessionPoint]) -> str | None:
    counts = Counter(f for p in points for f in p.faults)
    return counts.most_common(1)[0][0] if counts else None


def attention_reasons(
    points: Sequence[SessionPoint],
    adherence_value: float,
    now: datetime,
    cfg: ScoringConfig,
) -> list[AttentionReason]:
    """Needs-attention rules (Appendix D). Returns every rule that fired, so the dashboard can
    show *why* a patient is flagged (R-13)."""
    reasons: list[AttentionReason] = []
    ordered = sorted(points, key=lambda p: p.started_at)

    if adherence_value < cfg.attention_min_adherence:
        reasons.append(AttentionReason.LOW_ADHERENCE)

    last_n = ordered[-cfg.attention_score_window_sessions :]
    if last_n and sum(p.form_score for p in last_n) / len(last_n) < cfg.attention_min_avg_score:
        reasons.append(AttentionReason.LOW_SCORE)

    if not ordered or (now - ordered[-1].started_at).days >= cfg.attention_max_days_inactive:
        reasons.append(AttentionReason.INACTIVE)

    k = cfg.attention_declining_sessions
    if len(ordered) >= k:
        tail = [p.form_score for p in ordered[-k:]]
        if all(a > b for a, b in zip(tail, tail[1:], strict=False)):
            reasons.append(AttentionReason.DECLINING)

    return reasons
