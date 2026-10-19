from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.ai.llm_client import get_llm_client
from app.auth import CurrentUser, authorize_patient, get_current_user, require_role
from app.config import Settings, get_settings
from app.db import get_db
from app.models import Patient, PatientIdentity, Prescription
from app.schemas import (
    MeOut,
    PatientSummaryOut,
    PrescriptionIn,
    PrescriptionOut,
    WeeklySummaryOut,
)
from app.services import get_prescription, patient_summary, utcnow, week_of_program, weekly_summary

router = APIRouter(tags=["patients"])


@router.get("/me", response_model=MeOut)
def me(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    out = MeOut(user_id=user.id, role=user.role, display_name=user.display_name)
    if user.patient_id:
        patient = db.get(Patient, user.patient_id)
        ident = db.get(PatientIdentity, user.patient_id)
        out.display_name = ident.name.split()[0] if ident else None  # first name for greeting
        out.patient_id = patient.id
        out.prescription = PrescriptionOut.model_validate(get_prescription(db, patient))
        out.program_week = week_of_program(patient, utcnow())
    return out


@router.get("/patients/{patient_id}/summary", response_model=PatientSummaryOut)
def summary(
    patient_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return patient_summary(db, authorize_patient(db, user, patient_id))


@router.patch("/patients/{patient_id}/prescription", response_model=PrescriptionOut)
def update_prescription(
    patient_id: str,
    body: PrescriptionIn,
    user: CurrentUser = Depends(require_role("pt", "admin")),
    db: Session = Depends(get_db),
):
    patient = authorize_patient(db, user, patient_id)
    rx = patient.prescription or Prescription(patient_id=patient.id)
    for k, v in body.model_dump().items():
        setattr(rx, k, v)
    rx.updated_at = utcnow()
    db.add(rx)
    db.commit()
    return PrescriptionOut.model_validate(rx)


@router.get("/patients/{patient_id}/weekly-summary", response_model=WeeklySummaryOut)
def get_weekly_summary(
    patient_id: str,
    user: CurrentUser = Depends(require_role("pt", "admin")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    patient = authorize_patient(db, user, patient_id)
    text, source = weekly_summary(db, patient, get_llm_client(settings))
    return WeeklySummaryOut(patient_id=patient_id, text=text, source=source)
