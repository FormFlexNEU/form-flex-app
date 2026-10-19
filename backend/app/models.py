"""SQLAlchemy models (SRS Appendix A).

Privacy layout (FR-B-09, SEC-04, DEID-09): every data table keys on a pseudonymous
`patients.id`. Names and contact details live only in `patient_identity`, which is the
single place that links a login (`users`) to a patient record.
"""

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(UTC)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    auth_uid: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    role: Mapped[str] = mapped_column(String(16))  # patient | pt | admin
    # Display name for staff accounts only. Patient names live in patient_identity.
    display_name: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Patient(Base):
    __tablename__ = "patients"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    pt_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    protocol_id: Mapped[str] = mapped_column(String(64), default="bicep_curl_v1")
    start_date: Mapped[date] = mapped_column(Date, default=date.today)

    prescription: Mapped["Prescription | None"] = relationship(
        back_populates="patient", uselist=False
    )


class PatientIdentity(Base):
    """Restricted table: direct identifiers. Never joined into AI payloads or logs."""

    __tablename__ = "patient_identity"

    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), primary_key=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    contact: Mapped[str | None] = mapped_column(String(320))


class Device(Base):
    __tablename__ = "devices"

    device_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    registered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    status: Mapped[str] = mapped_column(String(16), default="active")


class Invite(Base):
    __tablename__ = "invites"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    pt_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"))
    code_hash: Mapped[str] = mapped_column(String(128))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Prescription(Base):
    __tablename__ = "prescriptions"

    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), primary_key=True)
    exercise: Mapped[str] = mapped_column(String(32), default="bicep_curl")
    limb: Mapped[str] = mapped_column(String(8), default="right")
    sessions_per_week: Mapped[int] = mapped_column(Integer, default=5)
    reps_per_set: Mapped[int] = mapped_column(Integer, default=10)
    target_rom_deg: Mapped[float] = mapped_column(Float, default=130.0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    patient: Mapped[Patient] = relationship(back_populates="prescription")


class SessionRecord(Base):
    __tablename__ = "sessions"

    # Client-generated UUID: makes ingestion idempotent (FR-B-12).
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    device_id: Mapped[str | None] = mapped_column(String(64))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    duration_s: Mapped[float] = mapped_column(Float)
    reps_completed: Mapped[int] = mapped_column(Integer)
    reps_prescribed: Mapped[int] = mapped_column(Integer)
    form_score: Mapped[float] = mapped_column(Float)
    avg_rom_pct: Mapped[float] = mapped_column(Float)
    packets_dropped: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(String(8))  # mock | replay | live
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    reps: Mapped[list["Rep"]] = relationship(
        back_populates="session", order_by="Rep.index", cascade="all, delete-orphan"
    )


class Rep(Base):
    __tablename__ = "reps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), index=True)
    index: Mapped[int] = mapped_column(Integer)
    duration_ms: Mapped[int] = mapped_column(Integer)
    peak_elbow_deg: Mapped[float] = mapped_column(Float)
    min_elbow_deg: Mapped[float] = mapped_column(Float)
    rom_pct: Mapped[float] = mapped_column(Float)
    upper_arm_tilt_dev_deg: Mapped[float] = mapped_column(Float)
    waist_tilt_dev_deg: Mapped[float | None] = mapped_column(Float)
    forearm_peak_gyro_dps: Mapped[float] = mapped_column(Float)
    upper_arm_peak_gyro_dps: Mapped[float] = mapped_column(Float)
    faults: Mapped[list[str]] = mapped_column(JSON, default=list)
    score: Mapped[float] = mapped_column(Float)

    session: Mapped[SessionRecord] = relationship(back_populates="reps")


class Tip(Base):
    __tablename__ = "tips"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), index=True)
    text: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(8))  # rule | ai
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Threshold(Base):
    __tablename__ = "thresholds"
    __table_args__ = (UniqueConstraint("scope", "patient_id", "name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scope: Mapped[str] = mapped_column(String(8))  # global | patient
    patient_id: Mapped[str | None] = mapped_column(ForeignKey("patients.id"))
    name: Mapped[str] = mapped_column(String(64))
    value: Mapped[float] = mapped_column(Float)


class PtNote(Base):
    __tablename__ = "pt_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    pt_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor_id: Mapped[str] = mapped_column(String(36))
    patient_id: Mapped[str | None] = mapped_column(String(36))
    action: Mapped[str] = mapped_column(String(64))
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
