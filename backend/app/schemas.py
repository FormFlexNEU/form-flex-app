"""API and data-contract schemas. RepEvent mirrors SRS Appendix C (hub -> phone -> backend)."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Role = Literal["patient", "pt", "admin"]
DataSourceName = Literal["mock", "replay", "live"]
TrendName = Literal["improving", "steady", "declining"]


class RepEvent(BaseModel):
    """Per-rep features, computed on the hub (or by app.datasource.imu_csv from a recording).

    Angles are in degrees and already calibrated: 0 deg elbow = the arm hanging straight, and
    tilt deviations are measured from the calibration (rest) pose. Gyro values are deg/s.
    """

    model_config = ConfigDict(extra="forbid")

    rep_index: int = Field(ge=0)
    t_start_ms: int = Field(ge=0)
    t_end_ms: int = Field(ge=0)
    peak_elbow_deg: float = Field(ge=0, le=200)  # top of the curl
    min_elbow_deg: float = Field(ge=0, le=200)  # bottom of the curl
    upper_arm_tilt_dev_deg: float = Field(ge=0, le=180)  # max upper-arm movement from rest
    waist_tilt_dev_deg: float | None = Field(default=None, ge=0, le=180)  # None: no waist sensor
    forearm_peak_gyro_dps: float = Field(ge=0)
    upper_arm_peak_gyro_dps: float = Field(ge=0)
    packets_dropped: int = Field(default=0, ge=0)
    seq: int | None = None


# ---- Sessions ---------------------------------------------------------------------------


class SessionIngest(BaseModel):
    """Upload from the patient app. The patient is taken from the auth token, never the body."""

    model_config = ConfigDict(extra="forbid")

    id: UUID  # client-generated (FR-B-12)
    started_at: datetime
    device_id: str | None = None
    source: DataSourceName
    reps_prescribed: int = Field(ge=1, le=50)
    events: list[RepEvent] = Field(min_length=1, max_length=50)


class RepOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    index: int
    duration_ms: int
    peak_elbow_deg: float
    min_elbow_deg: float
    rom_pct: float
    upper_arm_tilt_dev_deg: float
    waist_tilt_dev_deg: float | None
    faults: list[str]
    score: float


class TipOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    text: str
    source: Literal["rule", "ai"]


class SessionSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    started_at: datetime
    reps_completed: int
    reps_prescribed: int
    form_score: float
    avg_rom_pct: float
    source: DataSourceName


class SessionDetailOut(SessionSummaryOut):
    duration_s: float
    packets_dropped: int
    reps: list[RepOut]
    tip: TipOut | None = None


class IngestResult(BaseModel):
    session: SessionDetailOut
    created: bool  # False when the upload was a duplicate retry


# ---- Patients / prescriptions -----------------------------------------------------------


class PrescriptionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exercise: Literal["bicep_curl"] = "bicep_curl"
    limb: Literal["left", "right"] = "right"
    sessions_per_week: int = Field(default=5, ge=1, le=14)
    reps_per_set: int = Field(default=10, ge=8, le=15)
    target_rom_deg: float = Field(default=130.0, gt=0, le=180)


class PrescriptionOut(PrescriptionIn):
    model_config = ConfigDict(from_attributes=True)


class PatientCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    contact: str | None = Field(default=None, max_length=320)
    prescription: PrescriptionIn = PrescriptionIn()


class PatientSummaryOut(BaseModel):
    patient_id: str
    sessions_total: int
    adherence_7d: float
    adherence_28d: float
    trend: TrendName
    trend_pct: float
    avg_score_recent: float | None
    avg_rom_pct_recent: float | None
    most_common_fault: str | None
    last_session_at: datetime | None
    attention_reasons: list[str]


class MeOut(BaseModel):
    user_id: str
    role: Role
    display_name: str | None
    patient_id: str | None = None
    prescription: PrescriptionOut | None = None
    program_week: int | None = None


# ---- PT dashboard -----------------------------------------------------------------------


class RosterRow(BaseModel):
    patient_id: str
    name: str
    adherence_7d: float
    form_score: float | None
    most_common_fault: str | None
    last_session_at: datetime | None
    trend: TrendName
    attention_reasons: list[str]
    attention_labels: list[str]


class RosterOut(BaseModel):
    pt_name: str | None
    caseload_size: int
    avg_adherence: float
    most_common_fault: str | None
    needs_attention_count: int
    rows: list[RosterRow]


class PatientCreated(BaseModel):
    patient_id: str


class NoteIn(BaseModel):
    note: str = Field(min_length=1, max_length=5000)


class NoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    note: str
    created_at: datetime


# ---- Devices / thresholds / AI ----------------------------------------------------------


class DeviceRegister(BaseModel):
    device_id: str = Field(min_length=4, max_length=64)


class ThresholdPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: Literal["global", "patient"] = "global"
    patient_id: str | None = None
    values: dict[str, float]


class WeeklySummaryOut(BaseModel):
    patient_id: str
    text: str
    source: Literal["rule", "ai"]


class MockSessionRequest(BaseModel):
    persona: Literal["good", "elbow_flare", "incomplete_rom", "rushed", "leaning"] = "good"
    reps: int = Field(default=10, ge=1, le=15)
    started_at: date | None = None
