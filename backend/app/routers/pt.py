from collections import Counter

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser, authorize_patient, require_role
from app.db import get_db
from app.models import Patient, PatientIdentity, Prescription, PtNote
from app.schemas import NoteIn, NoteOut, PatientCreate, PatientCreated, RosterOut, RosterRow
from app.scoring.metrics import ATTENTION_LABELS, AttentionReason
from app.services import patient_summary, utcnow

router = APIRouter(prefix="/pt", tags=["pt"])


@router.get("/roster", response_model=RosterOut)
def roster(user: CurrentUser = Depends(require_role("pt")), db: Session = Depends(get_db)):
    now = utcnow()
    patients = db.scalars(select(Patient).where(Patient.pt_id == user.id)).all()
    names = {
        i.patient_id: i.name
        for i in db.scalars(
            select(PatientIdentity).where(PatientIdentity.patient_id.in_([p.id for p in patients]))
        )
    }

    rows: list[RosterRow] = []
    for p in patients:
        s = patient_summary(db, p, now)
        rows.append(
            RosterRow(
                patient_id=p.id,
                name=names.get(p.id, "Unknown"),
                adherence_7d=s.adherence_7d,
                form_score=s.avg_score_recent,
                most_common_fault=s.most_common_fault,
                last_session_at=s.last_session_at,
                trend=s.trend,
                attention_reasons=s.attention_reasons,
                attention_labels=[
                    ATTENTION_LABELS[AttentionReason(r)] for r in s.attention_reasons
                ],
            )
        )
    # Triage first: flagged patients on top, then lowest adherence.
    rows.sort(key=lambda r: (not r.attention_reasons, r.adherence_7d))
    faults = Counter(r.most_common_fault for r in rows if r.most_common_fault)
    return RosterOut(
        pt_name=user.display_name,
        caseload_size=len(rows),
        avg_adherence=sum(r.adherence_7d for r in rows) / len(rows) if rows else 0.0,
        most_common_fault=faults.most_common(1)[0][0] if faults else None,
        needs_attention_count=sum(1 for r in rows if r.attention_reasons),
        rows=rows,
    )


@router.post("/patients", response_model=PatientCreated, status_code=status.HTTP_201_CREATED)
def add_patient(
    body: PatientCreate,
    user: CurrentUser = Depends(require_role("pt")),
    db: Session = Depends(get_db),
):
    patient = Patient(pt_id=user.id)
    db.add(patient)
    db.flush()
    db.add(PatientIdentity(patient_id=patient.id, name=body.name, contact=body.contact))
    db.add(Prescription(patient_id=patient.id, **body.prescription.model_dump()))
    db.commit()
    return PatientCreated(patient_id=patient.id)


@router.post("/invites", status_code=status.HTTP_501_NOT_IMPLEMENTED)
def create_invite(user: CurrentUser = Depends(require_role("pt"))):
    # AUTH-06 / FR-T-14: single-use, expiring invite codes (Phase 8).
    raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, "Invites arrive in Phase 8")


@router.get("/patients/{patient_id}/notes", response_model=list[NoteOut])
def list_notes(
    patient_id: str,
    user: CurrentUser = Depends(require_role("pt")),
    db: Session = Depends(get_db),
):
    authorize_patient(db, user, patient_id)
    return db.scalars(
        select(PtNote).where(PtNote.patient_id == patient_id).order_by(PtNote.created_at.desc())
    ).all()


@router.post("/patients/{patient_id}/notes", response_model=NoteOut, status_code=201)
def add_note(
    patient_id: str,
    body: NoteIn,
    user: CurrentUser = Depends(require_role("pt")),
    db: Session = Depends(get_db),
):
    authorize_patient(db, user, patient_id)
    note = PtNote(patient_id=patient_id, pt_id=user.id, note=body.note)
    db.add(note)
    db.commit()
    return note
