"""Application services: glue between DB rows, the scoring engine, and the AI layer.

Routers stay thin; anything with logic lives here so it can be tested without HTTP.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.llm_client import LLMClient
from app.ai.payload import FaultCount, WeeklyPayload, build_tip_payload
from app.ai.tips import generate_tip, generate_weekly_summary, rule_tip
from app.models import (
    Patient,
    PatientIdentity,
    Prescription,
    Rep,
    SessionRecord,
    Threshold,
    Tip,
)
from app.schemas import (
    PatientSummaryOut,
    RepOut,
    SessionDetailOut,
    SessionIngest,
    TipOut,
)
from app.scoring.config import ScoringConfig, default_config
from app.scoring.engine import score_session
from app.scoring.metrics import (
    SessionPoint,
    adherence,
    attention_reasons,
    most_common_fault,
    trend,
)


def utcnow() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime) -> datetime:
    # sqlite drops tzinfo; everything is stored as UTC.
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


# ---- Config -----------------------------------------------------------------------------


def load_config(db: Session, patient_id: str | None = None) -> ScoringConfig:
    cfg = default_config()
    global_rows = db.scalars(select(Threshold).where(Threshold.scope == "global")).all()
    cfg = cfg.with_overrides({t.name: t.value for t in global_rows})
    if patient_id:
        rows = db.scalars(
            select(Threshold).where(
                Threshold.scope == "patient", Threshold.patient_id == patient_id
            )
        ).all()
        cfg = cfg.with_overrides({t.name: t.value for t in rows})
    return cfg


def get_prescription(db: Session, patient: Patient) -> Prescription:
    return patient.prescription or Prescription(patient_id=patient.id)


def known_identifiers(db: Session, patient_id: str) -> list[str]:
    """Identity values for the output guard (DEID-05). Never put these in a payload."""
    ident = db.get(PatientIdentity, patient_id)
    if not ident:
        return []
    values = [ident.name, *ident.name.split(), ident.contact or ""]
    return [v for v in values if len(v) >= 3]


def week_of_program(patient: Patient, at: datetime) -> int:
    return max(1, (at.date() - patient.start_date).days // 7 + 1)


# ---- Sessions ---------------------------------------------------------------------------


def latest_tip(db: Session, session_id: str) -> Tip | None:
    tips = db.scalars(select(Tip).where(Tip.session_id == session_id)).all()
    if not tips:
        return None
    return max(tips, key=lambda t: (t.source == "ai", _aware(t.created_at)))


def session_detail(db: Session, rec: SessionRecord) -> SessionDetailOut:
    tip = latest_tip(db, rec.id)
    return SessionDetailOut(
        id=rec.id,
        started_at=_aware(rec.started_at),
        reps_completed=rec.reps_completed,
        reps_prescribed=rec.reps_prescribed,
        form_score=rec.form_score,
        avg_rom_pct=rec.avg_rom_pct,
        source=rec.source,
        duration_s=rec.duration_s,
        packets_dropped=rec.packets_dropped,
        reps=[RepOut.model_validate(r) for r in rec.reps],
        tip=TipOut.model_validate(tip) if tip else None,
    )


def ingest_session(
    db: Session, patient: Patient, body: SessionIngest
) -> tuple[SessionRecord, bool]:
    """Idempotent on the client UUID (FR-B-12): a retry returns the stored session unchanged."""
    session_id = str(body.id)
    existing = db.get(SessionRecord, session_id)
    if existing is not None:
        if existing.patient_id != patient.id:
            raise PermissionError("Session ID belongs to another patient")
        return existing, False

    rx = get_prescription(db, patient)
    scored = score_session(body.events, rx.target_rom_deg, load_config(db, patient.id))
    rec = SessionRecord(
        id=session_id,
        patient_id=patient.id,
        device_id=body.device_id,
        started_at=_aware(body.started_at).astimezone(UTC),
        duration_s=scored.duration_s,
        reps_completed=scored.reps_completed,
        reps_prescribed=body.reps_prescribed,
        form_score=scored.form_score,
        avg_rom_pct=scored.avg_rom_pct,
        packets_dropped=scored.packets_dropped,
        source=body.source,
        reps=[
            Rep(
                index=r.index,
                duration_ms=r.duration_ms,
                peak_elbow_deg=r.peak_elbow_deg,
                min_elbow_deg=r.min_elbow_deg,
                rom_pct=r.rom_pct,
                upper_arm_tilt_dev_deg=r.upper_arm_tilt_dev_deg,
                waist_tilt_dev_deg=r.waist_tilt_dev_deg,
                forearm_peak_gyro_dps=r.forearm_peak_gyro_dps,
                upper_arm_peak_gyro_dps=r.upper_arm_peak_gyro_dps,
                faults=[str(f) for f in r.faults],
                score=r.score,
            )
            for r in scored.reps
        ],
    )
    db.add(rec)
    # Rule-based tip right away; the AI tip is an upgrade requested separately (3.6).
    fault = scored.most_common_fault
    db.add(Tip(session_id=session_id, text=rule_tip(str(fault) if fault else None), source="rule"))
    db.commit()
    db.refresh(rec)
    return rec, True


def ai_tip_for_session(db: Session, rec: SessionRecord, llm: LLMClient) -> Tip:
    cached = latest_tip(db, rec.id)
    if cached and cached.source == "ai":  # FR-A-12
        return cached

    patient = db.get(Patient, rec.patient_id)
    history = db.scalars(
        select(SessionRecord)
        .where(SessionRecord.patient_id == rec.patient_id)
        .order_by(SessionRecord.started_at)
    ).all()
    idx = next(i for i, s in enumerate(history) if s.id == rec.id)
    prev = history[idx - 1] if idx > 0 else None
    started = _aware(rec.started_at)
    points = [_point(s) for s in history[: idx + 1]]
    trend_value, _ = trend(points, started, load_config(db, rec.patient_id))

    fault_counts: dict[str, int] = {}
    for r in rec.reps:
        for f in r.faults:
            fault_counts[f] = fault_counts.get(f, 0) + 1

    payload = build_tip_payload(
        session_number=idx + 1,
        week_of_program=week_of_program(patient, started),
        reps_completed=rec.reps_completed,
        reps_prescribed=rec.reps_prescribed,
        form_score=rec.form_score,
        avg_rom_pct=rec.avg_rom_pct,
        fault_counts=fault_counts,
        trend=str(trend_value),
        days_since_last_session=(started - _aware(prev.started_at)).days if prev else None,
    )
    text, source = generate_tip(llm, payload, known_identifiers(db, rec.patient_id))
    if source == "rule" and cached:
        return cached
    tip = Tip(session_id=rec.id, text=text, source=source)
    db.add(tip)
    db.commit()
    return tip


# ---- Metrics ----------------------------------------------------------------------------


def _point(rec: SessionRecord) -> SessionPoint:
    return SessionPoint(
        started_at=_aware(rec.started_at),
        form_score=rec.form_score,
        faults=[f for r in rec.reps for f in r.faults],
    )


def patient_points(
    db: Session, patient_id: str, since: datetime | None = None
) -> list[SessionPoint]:
    q = select(SessionRecord).where(SessionRecord.patient_id == patient_id)
    if since is not None:
        q = q.where(SessionRecord.started_at >= since)
    return [_point(s) for s in db.scalars(q.order_by(SessionRecord.started_at)).all()]


def patient_summary(
    db: Session, patient: Patient, now: datetime | None = None
) -> PatientSummaryOut:
    now = now or utcnow()
    cfg = load_config(db, patient.id)
    rx = get_prescription(db, patient)
    points = patient_points(db, patient.id, since=now - timedelta(days=90))
    times = [p.started_at for p in points]

    adh7 = adherence(times, rx.sessions_per_week, cfg.adherence_window_days, now)
    adh28 = adherence(times, rx.sessions_per_week, 28, now)
    trend_value, trend_pct = trend(points, now, cfg)
    recent = [p for p in points if p.started_at >= now - timedelta(days=28)]
    last_n = points[-cfg.attention_score_window_sessions :]

    recent_recs = db.scalars(
        select(SessionRecord).where(
            SessionRecord.patient_id == patient.id,
            SessionRecord.started_at >= now - timedelta(days=cfg.adherence_window_days),
        )
    ).all()
    return PatientSummaryOut(
        patient_id=patient.id,
        sessions_total=len(points),
        adherence_7d=adh7,
        adherence_28d=adh28,
        trend=str(trend_value),
        trend_pct=round(trend_pct, 1),
        avg_score_recent=(sum(p.form_score for p in last_n) / len(last_n)) if last_n else None,
        avg_rom_pct_recent=(sum(s.avg_rom_pct for s in recent_recs) / len(recent_recs))
        if recent_recs
        else None,
        most_common_fault=most_common_fault(recent),
        last_session_at=points[-1].started_at if points else None,
        attention_reasons=[str(r) for r in attention_reasons(points, adh7, now, cfg)],
    )


def weekly_summary(
    db: Session, patient: Patient, llm: LLMClient, now: datetime | None = None
) -> tuple[str, str]:
    now = now or utcnow()
    s = patient_summary(db, patient, now)
    rx = get_prescription(db, patient)
    week = patient_points(db, patient.id, since=now - timedelta(days=7))
    counts: dict[str, int] = {}
    for p in week:
        for f in p.faults:
            counts[f] = counts.get(f, 0) + 1
    payload = WeeklyPayload(
        week_of_program=week_of_program(patient, now),
        sessions_completed_7d=len(week),
        sessions_prescribed_7d=rx.sessions_per_week,
        adherence_pct_7d=round(s.adherence_7d * 100),
        avg_score_7d=round(sum(p.form_score for p in week) / len(week)) if week else None,
        avg_rom_pct_7d=round(s.avg_rom_pct_recent * 100) if s.avg_rom_pct_recent else None,
        fault_counts_7d=[FaultCount(fault=f, reps=n) for f, n in sorted(counts.items())],
        trend=s.trend,
        days_since_last_session=(now - s.last_session_at).days if s.last_session_at else None,
    )
    return generate_weekly_summary(llm, payload, known_identifiers(db, patient.id))
