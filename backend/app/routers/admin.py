"""Devices, thresholds, and dev-only tools."""

from datetime import UTC, datetime, time
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser, authorize_patient, require_role
from app.config import Settings, get_settings
from app.datasource import MockSource
from app.db import get_db
from app.models import Device, Patient, Threshold
from app.schemas import (
    DeviceRegister,
    IngestResult,
    MockSessionRequest,
    SessionIngest,
    ThresholdPatch,
)
from app.scoring.config import ScoringConfig
from app.services import get_prescription, ingest_session, load_config, session_detail

router = APIRouter(tags=["admin"])


@router.post("/devices/register", status_code=status.HTTP_201_CREATED)
def register_device(
    body: DeviceRegister,
    user: CurrentUser = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    existing = db.get(Device, body.device_id)
    if existing and existing.patient_id != user.patient_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Device registered to another account")
    if not existing:
        db.add(Device(device_id=body.device_id, patient_id=user.patient_id))
        db.commit()
    return {"device_id": body.device_id}


@router.get("/thresholds", response_model=ScoringConfig)
def get_thresholds(
    patient_id: str | None = None,
    user: CurrentUser = Depends(require_role("pt", "admin")),
    db: Session = Depends(get_db),
):
    if patient_id:
        authorize_patient(db, user, patient_id)
    return load_config(db, patient_id)


@router.patch("/thresholds", response_model=ScoringConfig)
def patch_thresholds(
    body: ThresholdPatch,
    user: CurrentUser = Depends(require_role("pt", "admin")),
    db: Session = Depends(get_db),
):
    if body.scope == "global" and user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only admins change global thresholds")
    if body.scope == "patient":
        if not body.patient_id:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "patient_id required")
        authorize_patient(db, user, body.patient_id)
    unknown = set(body.values) - set(ScoringConfig.model_fields)
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Unknown: {sorted(unknown)}")

    pid = body.patient_id if body.scope == "patient" else None
    for name, value in body.values.items():
        row = db.scalar(
            select(Threshold).where(
                Threshold.scope == body.scope, Threshold.patient_id == pid, Threshold.name == name
            )
        )
        if row is None:
            row = Threshold(scope=body.scope, patient_id=pid, name=name, value=value)
        row.value = value
        db.add(row)
    db.commit()
    return load_config(db, pid)


@router.post("/dev/mock/session", response_model=IngestResult, tags=["dev"])
def mock_session(
    body: MockSessionRequest,
    patient_id: str,
    user: CurrentUser = Depends(require_role("admin", "pt")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    if settings.auth_mode != "dev":
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    patient: Patient = authorize_patient(db, user, patient_id)
    started = (
        datetime.combine(body.started_at, time(9, 0), tzinfo=UTC)
        if body.started_at
        else datetime.now(UTC)
    )
    ingest = SessionIngest(
        id=uuid4(),
        started_at=started,
        source="mock",
        reps_prescribed=get_prescription(db, patient).reps_per_set,
        events=MockSource(body.persona).next_session(body.reps),
    )
    rec, created = ingest_session(db, patient, ingest)
    return IngestResult(session=session_detail(db, rec), created=created)
