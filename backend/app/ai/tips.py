"""Patient tips and PT weekly summaries.

Rule-based text always exists (FR-A-02); AI output replaces it only if the call succeeds and
passes validation (FR-A-11). Only de-identified payloads are logged (DEID-06).
"""

import logging
from collections.abc import Iterable

from pydantic import BaseModel

from app.ai.guards import is_safe_output
from app.ai.llm_client import LLMClient, LLMError
from app.ai.payload import TipPayload, WeeklyPayload

log = logging.getLogger(__name__)

RULE_TIPS: dict[str | None, str] = {
    "upper_arm_swing": "Keep your elbow tucked by your side. Only your forearm should move.",
    "incomplete_rom": "Try to bring the weight all the way up toward your shoulder each time.",
    "incomplete_extension": "Let your arm straighten all the way at the bottom of each curl.",
    "too_fast": "Slow down. Count to two on the way up and two on the way down.",
    "body_lean": "Stand tall and keep your body still. Let your arm do the work.",
    None: "Great form. Keep moving slowly and steadily like you did today.",
}

FAULT_LABELS: dict[str, str] = {
    "upper_arm_swing": "elbow moving",
    "incomplete_rom": "not lifting all the way",
    "incomplete_extension": "not lowering all the way",
    "too_fast": "moving too fast",
    "body_lean": "leaning or swinging the body",
}

TIP_SYSTEM = """You write one short exercise-form tip for an older adult doing at-home bicep \
curls as part of physical therapy. You receive de-identified session metrics as JSON.
Rules:
- One or two plain sentences, under 200 characters, warm and encouraging.
- Focus on the most frequent fault, if any. No numbers, no jargon.
- Exercise-form guidance only. Never diagnose, never mention medication, pain treatment, or \
changing the plan. If unsure, say to check with their physical therapist."""

WEEKLY_SYSTEM = """You write a 2 to 4 sentence weekly summary for a physical therapist about \
one patient's at-home bicep curl sessions. You receive de-identified weekly metrics as JSON. \
State adherence, form trend, and the main fault plainly. Do not diagnose or recommend \
treatment changes; the PT decides."""


# No maxLength in the schemas: not every provider's strict JSON mode accepts it. Length is
# enforced afterwards by is_safe_output(max_len=...).
class TipText(BaseModel):
    tip: str


class SummaryText(BaseModel):
    summary: str


def rule_tip(most_common_fault: str | None) -> str:
    return RULE_TIPS.get(most_common_fault, RULE_TIPS[None])


def generate_tip(
    client: LLMClient,
    payload: TipPayload,
    known_identifiers: Iterable[str] = (),
) -> tuple[str, str]:
    """Returns (text, source) where source is "ai" or "rule"."""
    counts = {fc.fault: fc.reps for fc in payload.fault_counts if fc.reps}
    fallback = rule_tip(max(counts, key=counts.__getitem__) if counts else None)
    log.info("tip request payload=%s", payload.model_dump_json())
    try:
        out = client.generate_structured(system=TIP_SYSTEM, payload=payload, output=TipText)
    except LLMError as exc:
        log.info("tip fallback: %s", exc)
        return fallback, "rule"
    if not is_safe_output(out.tip, known_identifiers):
        log.warning("tip discarded by output guard")
        return fallback, "rule"
    return out.tip, "ai"


def rule_weekly_summary(p: WeeklyPayload) -> str:
    parts = [
        f"Completed {p.sessions_completed_7d} of {p.sessions_prescribed_7d} prescribed "
        f"sessions this week ({p.adherence_pct_7d}% adherence)."
    ]
    if p.avg_score_7d is not None:
        parts.append(f"Average form score {p.avg_score_7d}, trend {p.trend}.")
    top = max(p.fault_counts_7d, key=lambda fc: fc.reps, default=None)
    if top and top.reps:
        parts.append(f"Most common fault: {FAULT_LABELS[top.fault]} ({top.reps} reps).")
    return " ".join(parts)


def generate_weekly_summary(
    client: LLMClient, payload: WeeklyPayload, known_identifiers: Iterable[str] = ()
) -> tuple[str, str]:
    fallback = rule_weekly_summary(payload)
    log.info("weekly summary payload=%s", payload.model_dump_json())
    try:
        out = client.generate_structured(system=WEEKLY_SYSTEM, payload=payload, output=SummaryText)
    except LLMError as exc:
        log.info("weekly summary fallback: %s", exc)
        return fallback, "rule"
    if not is_safe_output(out.summary, known_identifiers, max_len=800):
        log.warning("weekly summary discarded by output guard")
        return fallback, "rule"
    return out.summary, "ai"
