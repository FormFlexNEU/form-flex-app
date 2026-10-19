"""Output checks for LLM text (FR-A-08, FR-A-11, DEID-05)."""

import re
from collections.abc import Iterable

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"\+?\d[\d\s().-]{7,}\d")
# Drug and treatment language only. "Prescribed sessions" is normal PT wording, so "prescri*"
# is deliberately not blocked; medication prescriptions are caught by the drug terms.
_MEDICAL = re.compile(
    r"\b(diagnos\w*|medications?|medicines?|dosages?|doses?|surgery|ibuprofen|opioids?"
    r"|painkillers?|stop (your )?therapy)\b",
    re.IGNORECASE,
)


def is_safe_output(text: str, known_identifiers: Iterable[str] = (), max_len: int = 400) -> bool:
    if not text.strip() or len(text) > max_len:
        return False
    if _EMAIL.search(text) or _PHONE.search(text) or _MEDICAL.search(text):
        return False
    lowered = text.lower()
    return not any(ident and ident.lower() in lowered for ident in known_identifiers)
