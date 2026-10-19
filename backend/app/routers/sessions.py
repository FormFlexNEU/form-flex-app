from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.llm_client import get_llm_client
from app.auth import CurrentUser, authorize_patient, get_current_user, require_role
from app.config import Settings, get_settings
from app.db import get_db
from app.models import Device, Patient, SessionRecord
from app.schemas import IngestResult, SessionDetailOut, SessionIngest, SessionSummaryOut, TipOut
from app.services import ai_tip_for_session, ingest_session, session_detail

router = APIRouter(tags=["sessions"])


@router.post("/sessions", response_model=IngestResult)
def post_session(
    body: SessionIngest,
    response: Response,
    user: CurrentUser = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    if user.patient_id is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Account not linked to a patient")
    patient = db.get(Patient, user.patient_id)

    # BLE-SEC-02: if a device is reported, it must be registered to this patient.
    if body.device_id is not None:
        device = db.get(Device, body.device_id)
        if device is None or device.patient_id != patient.id or device.status != "active":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Device not registered to you")

    try:
        rec, created = ingest_session(db, patient, body)
    except PermissionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "Session ID conflict") from exc
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return IngestResult(session=session_detail(db, rec), created=created)


@router.get("/patients/{patient_id}/sessions", response_model=list[SessionSummaryOut])
def list_sessions(
    patient_id: str,
    limit: int = 50,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    authorize_patient(db, user, patient_id)
    rows = db.scalars(
        select(SessionRecord)
        .where(SessionRecord.patient_id == patient_id)
        .order_by(SessionRecord.started_at.desc())
        .limit(min(limit, 500))
    ).all()
    return [SessionSummaryOut.model_validate(r) for r in rows]


def _load_session(db: Session, user: CurrentUser, session_id: str) -> SessionRecord:
    rec = db.get(SessionRecord, session_id)
    if rec is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found")
    authorize_patient(db, user, rec.patient_id)
    return rec


@router.get("/sessions/{session_id}", response_model=SessionDetailOut)
def get_session(
    session_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return session_detail(db, _load_session(db, user, session_id))


@router.post("/sessions/{session_id}/tip", response_model=TipOut)
def post_tip(
    session_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    rec = _load_session(db, user, session_id)
    return TipOut.model_validate(ai_tip_for_session(db, rec, get_llm_client(settings)))
