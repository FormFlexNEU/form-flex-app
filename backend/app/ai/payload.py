"""Allowlist payload builder (DEID-01 .. DEID-03).

The ONLY way data reaches an LLM. Payloads are typed models with `extra="forbid"` holding only
numbers and enums: no names, IDs, free text, or calendar dates. If a field is not declared here,
it cannot be sent.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FaultName = Literal[
    "upper_arm_swing", "incomplete_rom", "incomplete_extension", "too_fast", "body_lean"
]
TrendName = Literal["improving", "steady", "declining"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FaultCount(_Strict):
    fault: FaultName
    reps: int = Field(ge=0, le=50)


class TipPayload(_Strict):
    """Inputs for a patient tip (FR-A-01)."""

    exercise: Literal["bicep_curl"] = "bicep_curl"
    session_number: int = Field(ge=1)
    week_of_program: int = Field(ge=1)
    reps_completed: int = Field(ge=0, le=50)
    reps_prescribed: int = Field(ge=1, le=50)
    form_score: int = Field(ge=0, le=100)
    avg_rom_pct: int = Field(ge=0, le=200)
    fault_counts: list[FaultCount]
    trend: TrendName
    days_since_last_session: int | None = Field(default=None, ge=0)


class WeeklyPayload(_Strict):
    """Inputs for a PT-facing weekly summary (FR-A-05). Relative time only."""

    exercise: Literal["bicep_curl"] = "bicep_curl"
    week_of_program: int = Field(ge=1)
    sessions_completed_7d: int = Field(ge=0)
    sessions_prescribed_7d: int = Field(ge=0)
    adherence_pct_7d: int = Field(ge=0, le=100)
    avg_score_7d: int | None = Field(default=None, ge=0, le=100)
    avg_rom_pct_7d: int | None = Field(default=None, ge=0, le=200)
    fault_counts_7d: list[FaultCount]
    trend: TrendName
    days_since_last_session: int | None = Field(default=None, ge=0)


def build_tip_payload(
    *,
    session_number: int,
    week_of_program: int,
    reps_completed: int,
    reps_prescribed: int,
    form_score: float,
    avg_rom_pct: float,
    fault_counts: dict[str, int],
    trend: str,
    days_since_last_session: int | None,
) -> TipPayload:
    """Keyword-only on purpose: callers pass derived values, never ORM objects."""
    return TipPayload(
        session_number=session_number,
        week_of_program=week_of_program,
        reps_completed=reps_completed,
        reps_prescribed=reps_prescribed,
        form_score=round(form_score),
        avg_rom_pct=round(avg_rom_pct * 100),
        fault_counts=[FaultCount(fault=f, reps=n) for f, n in sorted(fault_counts.items())],
        trend=trend,
        days_since_last_session=days_since_last_session,
    )
