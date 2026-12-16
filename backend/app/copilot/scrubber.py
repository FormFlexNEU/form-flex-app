"""Input scrubber (COPILOT_SPEC 7.2). Runs before the model sees anything the PT typed."""

import re
from dataclasses import dataclass, field

from app.copilot.pseudonyms import RosterEntry

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?<!\d)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)")
_LONG_DIGITS = re.compile(r"\b\d{6,}\b")


@dataclass
class ScrubResult:
    text: str
    removed: list[str] = field(default_factory=list)  # kinds removed, e.g. ["email"]
    ambiguous: list[str] = field(default_factory=list)  # first names matching >1 patient


def _sub_word(pattern: str, repl: str, text: str) -> tuple[str, int]:
    return re.subn(rf"(?<![\w-])@?{re.escape(pattern)}(?![\w-])", repl, text, flags=re.IGNORECASE)


def scrub(text: str, roster: list[RosterEntry]) -> ScrubResult:
    out = ScrubResult(text=text)

    for kind, rx in (("email", _EMAIL), ("phone", _PHONE), ("number", _LONG_DIGITS)):
        out.text, n = rx.subn("[removed]", out.text)
        if n:
            out.removed.append(kind)

    # Full names first (longest first, so "Ann Lee" wins over "Ann")
    for e in sorted(roster, key=lambda e: -len(e.name)):
        if e.name.strip():
            out.text, _ = _sub_word(e.name.strip(), e.token, out.text)

    # Then first names, only when unambiguous on this roster
    by_first: dict[str, list[RosterEntry]] = {}
    for e in roster:
        if e.name.strip():
            by_first.setdefault(e.name.split()[0].lower(), []).append(e)
    for first, entries in by_first.items():
        if not re.search(rf"(?<![\w-])@?{re.escape(first)}(?![\w-])", out.text, re.IGNORECASE):
            continue
        if len(entries) > 1:
            out.ambiguous.append(entries[0].name.split()[0])
        else:
            out.text, _ = _sub_word(first, entries[0].token, out.text)
    return out
