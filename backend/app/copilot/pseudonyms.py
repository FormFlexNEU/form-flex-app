"""Pseudonymous patient tokens (COPILOT_SPEC 7.1).

A token like `PAT-7F3K` is an HMAC of the patient's internal ID under a server secret, so it is
stable for the life of the secret but can't be derived from a name or account ID. The model only
ever sees tokens; names stay in `patient_identity` and are mapped back on the client.
"""

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from functools import lru_cache

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Patient, PatientIdentity

TOKEN_RE = re.compile(r"\bPAT-[A-Z0-9]{4}\b")
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I


@lru_cache
def _secret() -> bytes:
    return (get_settings().copilot_token_secret or secrets.token_hex(32)).encode()


def token_for(patient_id: str) -> str:
    digest = hmac.new(_secret(), patient_id.encode(), hashlib.sha256).digest()
    return "PAT-" + "".join(_ALPHABET[b % len(_ALPHABET)] for b in digest[:4])


@dataclass(frozen=True)
class RosterEntry:
    token: str
    patient_id: str
    name: str  # never sent to the model; used by the scrubber and output scan only


def roster(db: Session, pt_id: str) -> list[RosterEntry]:
    patients = db.scalars(select(Patient).where(Patient.pt_id == pt_id)).all()
    names = {
        i.patient_id: i.name
        for i in db.scalars(
            select(PatientIdentity).where(PatientIdentity.patient_id.in_([p.id for p in patients]))
        )
    }
    return [RosterEntry(token_for(p.id), p.id, names.get(p.id, "")) for p in patients]


def resolve(db: Session, pt_id: str, token: str) -> str | None:
    """Token -> internal patient ID, only if the patient is on this PT's roster."""
    token = token.strip().lstrip("@").upper()
    for e in roster(db, pt_id):
        if e.token == token:
            return e.patient_id
    return None
