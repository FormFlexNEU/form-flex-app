"""Rule-based rep scoring (FR-B-04, FR-B-05).

Operates on calibrated per-rep features (app.schemas.RepEvent), so it is identical for mock,
replay, and live data. Pure functions only: no DB, no AI (FR-A-09).

Faults come from three sensors: forearm + upper arm give the elbow angle; the upper-arm tilt
shows swing/flare (it should stay near its rest pose); the waist tilt shows body lean.
"""

from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum

from app.schemas import RepEvent
from app.scoring.config import ScoringConfig


class Fault(StrEnum):
    UPPER_ARM_SWING = "upper_arm_swing"
    INCOMPLETE_ROM = "incomplete_rom"
    INCOMPLETE_EXTENSION = "incomplete_extension"
    TOO_FAST = "too_fast"
    BODY_LEAN = "body_lean"


@dataclass(frozen=True)
class ScoredRep:
    index: int
    duration_ms: int
    peak_elbow_deg: float
    min_elbow_deg: float
    rom_pct: float
    upper_arm_tilt_dev_deg: float
    waist_tilt_dev_deg: float | None
    forearm_peak_gyro_dps: float
    upper_arm_peak_gyro_dps: float
    faults: list[Fault]
    score: float

    @property
    def clean(self) -> bool:
        return not self.faults


@dataclass(frozen=True)
class ScoredSession:
    reps: list[ScoredRep]
    form_score: float
    avg_rom_pct: float
    duration_s: float
    packets_dropped: int
    # Gaps in rep_index, surfaced rather than silently ignored (REL-02).
    missing_rep_indices: list[int] = field(default_factory=list)

    @property
    def reps_completed(self) -> int:
        return len(self.reps)

    @property
    def fault_counts(self) -> dict[Fault, int]:
        return dict(Counter(f for r in self.reps for f in r.faults))

    @property
    def most_common_fault(self) -> Fault | None:
        counts = self.fault_counts
        return max(counts, key=counts.__getitem__) if counts else None


def detect_faults(event: RepEvent, target_rom_deg: float, cfg: ScoringConfig) -> list[Fault]:
    faults: list[Fault] = []
    if event.upper_arm_tilt_dev_deg > cfg.swing_tilt_max_deg:
        faults.append(Fault.UPPER_ARM_SWING)
    if event.peak_elbow_deg < cfg.rom_min_pct * target_rom_deg:
        faults.append(Fault.INCOMPLETE_ROM)
    if event.min_elbow_deg > cfg.extension_max_deg:
        faults.append(Fault.INCOMPLETE_EXTENSION)
    duration = event.t_end_ms - event.t_start_ms
    if duration < cfg.min_rep_duration_ms or event.forearm_peak_gyro_dps > cfg.max_forearm_gyro_dps:
        faults.append(Fault.TOO_FAST)
    if event.waist_tilt_dev_deg is not None and event.waist_tilt_dev_deg > cfg.lean_tilt_max_deg:
        faults.append(Fault.BODY_LEAN)
    return faults


def _fault_weight(fault: Fault, cfg: ScoringConfig) -> float:
    return {
        Fault.UPPER_ARM_SWING: cfg.weight_upper_arm_swing,
        Fault.INCOMPLETE_ROM: cfg.weight_incomplete_rom,
        Fault.INCOMPLETE_EXTENSION: cfg.weight_incomplete_extension,
        Fault.TOO_FAST: cfg.weight_too_fast,
        Fault.BODY_LEAN: cfg.weight_body_lean,
    }[fault]


def score_rep(event: RepEvent, target_rom_deg: float, cfg: ScoringConfig) -> ScoredRep:
    faults = detect_faults(event, target_rom_deg, cfg)
    score = max(0.0, 100.0 - sum(_fault_weight(f, cfg) for f in faults))
    return ScoredRep(
        index=event.rep_index,
        duration_ms=event.t_end_ms - event.t_start_ms,
        peak_elbow_deg=event.peak_elbow_deg,
        min_elbow_deg=event.min_elbow_deg,
        rom_pct=event.peak_elbow_deg / target_rom_deg,
        upper_arm_tilt_dev_deg=event.upper_arm_tilt_dev_deg,
        waist_tilt_dev_deg=event.waist_tilt_dev_deg,
        forearm_peak_gyro_dps=event.forearm_peak_gyro_dps,
        upper_arm_peak_gyro_dps=event.upper_arm_peak_gyro_dps,
        faults=faults,
        score=score,
    )


def score_session(
    events: list[RepEvent], target_rom_deg: float, cfg: ScoringConfig
) -> ScoredSession:
    ordered = sorted(events, key=lambda e: e.rep_index)
    reps = [score_rep(e, target_rom_deg, cfg) for e in ordered]
    if not reps:
        return ScoredSession(
            reps=[], form_score=0.0, avg_rom_pct=0.0, duration_s=0.0, packets_dropped=0
        )

    seen = {r.index for r in reps}
    missing = [i for i in range(min(seen), max(seen) + 1) if i not in seen]
    return ScoredSession(
        reps=reps,
        form_score=sum(r.score for r in reps) / len(reps),
        avg_rom_pct=sum(r.rom_pct for r in reps) / len(reps),
        duration_s=(ordered[-1].t_end_ms - ordered[0].t_start_ms) / 1000,
        packets_dropped=sum(e.packets_dropped for e in ordered),
        missing_rep_indices=missing,
    )
