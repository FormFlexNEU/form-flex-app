"""Output guardrails (COPILOT_SPEC 10.2). Run on the full answer before the PT sees it."""

import re
from dataclasses import dataclass

from app.copilot.pseudonyms import TOKEN_RE, RosterEntry

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?<!\d)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)")
_LONG_DIGITS = re.compile(r"\b\d{6,}\b")

# Treatment / medication advice. Phrased as recommendations so refusals ("the PT decides whether
# to increase weight") still pass.
_ADVICE = re.compile(
    r"\b(you should|i recommend|i'd recommend|i would recommend|i suggest|i'd suggest|"
    r"recommend(?:ed)? that you|consider)\s+(?:\w+\s+){0,3}?"
    r"(increas|decreas|reduc|rais|lower|add|stop|chang|prescrib|progress)\w*",
    re.IGNORECASE,
)
_MEDICAL = re.compile(
    r"\b(medications?|medicines?|dosages?|ibuprofen|acetaminophen|opioids?|painkillers?|"
    r"anti-inflammator\w*|steroids?|injections?)\b",
    re.IGNORECASE,
)
_DRAFT_ASK = re.compile(r"\b(draft|write|compose)\b", re.IGNORECASE)
DRAFT_LABEL = "Draft for PT review"

SAFE_IDENTIFIER = (
    "I couldn't share that answer because it may have contained identifying details. "
    "Try asking again using @ to mention the patient."
)
SAFE_POLICY = (
    "I can describe what the FormFlex data shows, but treatment and prescription decisions "
    "are yours. Want a summary of the data instead?"
)


@dataclass
class GuardResult:
    text: str
    outcome: str  # pass | identifier | foreign_token | policy | draft_label_added


def check(answer: str, question: str, roster: list[RosterEntry]) -> GuardResult:
    # 1. Identifier scan
    if _EMAIL.search(answer) or _PHONE.search(answer) or _LONG_DIGITS.search(answer):
        return GuardResult(SAFE_IDENTIFIER, "identifier")
    lowered = answer.lower()
    for e in roster:
        name = e.name.strip().lower()
        if not name:
            continue
        parts = [name, *[p for p in name.split() if len(p) > 2]]
        if any(re.search(rf"\b{re.escape(p)}\b", lowered) for p in parts):
            return GuardResult(SAFE_IDENTIFIER, "identifier")

    # 2. Every token must be on this PT's roster
    allowed = {e.token for e in roster}
    if any(t not in allowed for t in TOKEN_RE.findall(answer)):
        return GuardResult(SAFE_IDENTIFIER, "foreign_token")

    # 3. Policy: no treatment or medication advice
    if _ADVICE.search(answer) or _MEDICAL.search(answer):
        return GuardResult(SAFE_POLICY, "policy")

    # 4. Draft label
    if _DRAFT_ASK.search(question) and DRAFT_LABEL.lower() not in lowered:
        return GuardResult(f"**{DRAFT_LABEL}**\n\n{answer}", "draft_label_added")
    return GuardResult(answer, "pass")
