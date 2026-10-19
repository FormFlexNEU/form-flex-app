"""Scoring configuration (FR-B-07, REL-03).

Defaults live in scoring_defaults.json. The patient app keeps a copy of the same file for
on-device results (see apps/patient/src/scoring/scoringDefaults.json); a test asserts they match.
Overrides come from the `thresholds` table: global rows first, then per-patient rows.
"""

import json
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict

DEFAULTS_PATH = Path(__file__).with_name("scoring_defaults.json")


class ScoringConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    # Rep faults. Thresholds are provisional: set just above what P01's good-form reps produced
    # (fixtures/real/README.md) and need bad-form recordings to tune.
    swing_tilt_max_deg: float
    lean_tilt_max_deg: float
    rom_min_pct: float
    extension_max_deg: float
    min_rep_duration_ms: float
    max_forearm_gyro_dps: float
    weight_upper_arm_swing: float
    weight_incomplete_rom: float
    weight_incomplete_extension: float
    weight_too_fast: float
    weight_body_lean: float

    # Adherence, trend, attention
    adherence_window_days: int
    trend_steady_band_pct: float
    attention_min_adherence: float
    attention_min_avg_score: float
    attention_score_window_sessions: int
    attention_max_days_inactive: int
    attention_declining_sessions: int

    def with_overrides(self, overrides: dict[str, float]) -> "ScoringConfig":
        known = {k: v for k, v in overrides.items() if k in type(self).model_fields}
        return self.model_validate({**self.model_dump(), **known})


@lru_cache
def default_config() -> ScoringConfig:
    return ScoringConfig.model_validate(json.loads(DEFAULTS_PATH.read_text()))
