"""Read-only copilot tools (COPILOT_SPEC 9).

Every tool reads `pt_id` from the run config (set by the API from the verified token), never from
the model. Every patient argument is a pseudonymous token checked against that PT's roster; an
unknown or foreign token gets the same `patient_not_on_roster` error either way.

Outputs: aggregates and rep-level summary features only. No names, contact info, internal IDs,
device IDs, calendar dates, free text by humans (PT notes), or raw sensor streams.
"""

from collections import Counter
from collections.abc import Callable
from datetime import timedelta
from typing import Literal

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.copilot.pseudonyms import resolve, roster
from app.db import SessionLocal
from app.models import Patient, SessionRecord
from app.scoring.metrics import ATTENTION_LABELS, AttentionReason
from app.services import (
    _aware,
    get_prescription,
    latest_tip,
    patient_summary,
    utcnow,
    week_of_program,
)

NOT_ON_ROSTER = {"error": "patient_not_on_roster"}
MAX_LIST = 25
Window = Literal[7, 28, 90]


def _pt(config: RunnableConfig) -> str:
    pt_id = (config or {}).get("configurable", {}).get("pt_id")
    if not pt_id:
        raise ValueError("pt_id missing from config")
    return pt_id


def _with_db(fn: Callable[[Session], dict]) -> dict:
    db = SessionLocal()
    try:
        return fn(db)
    finally:
        db.close()


def _sessions(db: Session, patient_id: str) -> list[SessionRecord]:
    return list(
        db.scalars(
            select(SessionRecord)
            .where(SessionRecord.patient_id == patient_id)
            .order_by(SessionRecord.started_at)
        )
    )


def _pct(x: float | None) -> int | None:
    return None if x is None else round(x * 100)


def _summary(db: Session, patient_id: str, token: str, window_days: int) -> dict:
    now = utcnow()
    p = db.get(Patient, patient_id)
    s = patient_summary(db, p, now)
    recs = [
        r
        for r in _sessions(db, patient_id)
        if _aware(r.started_at) >= now - timedelta(days=window_days)
    ]
    faults = Counter(f for r in recs for rep in r.reps for f in rep.faults)
    return {
        "patient": token,
        "window_days": window_days,
        "sessions_in_window": len(recs),
        "adherence_7d_pct": _pct(s.adherence_7d),
        "adherence_28d_pct": _pct(s.adherence_28d),
        "avg_form_score_window": round(sum(r.form_score for r in recs) / len(recs))
        if recs
        else None,
        "avg_rom_pct_window": round(sum(r.avg_rom_pct for r in recs) / len(recs) * 100)
        if recs
        else None,
        "trend": s.trend,
        "trend_pct": s.trend_pct,
        "fault_rep_counts": dict(faults.most_common()),
        "most_common_fault_28d": s.most_common_fault,
        "days_since_last_session": (now - _aware(s.last_session_at)).days
        if s.last_session_at
        else None,
        "attention": [ATTENTION_LABELS[AttentionReason(r)] for r in s.attention_reasons],
        "week_of_program": week_of_program(p, now),
    }


@tool
def list_roster(config: RunnableConfig) -> dict:
    """List every patient on this PT's roster with headline metrics: 7-day adherence %, recent
    average form score (0-100), most common fault, days since last session, trend, and any
    attention flags. Use for roster-wide questions ("who is struggling?")."""
    pt_id = _pt(config)

    def run(db: Session) -> dict:
        now = utcnow()
        rows = []
        for e in roster(db, pt_id)[:MAX_LIST]:
            s = patient_summary(db, db.get(Patient, e.patient_id), now)
            rows.append(
                {
                    "patient": e.token,
                    "adherence_7d_pct": _pct(s.adherence_7d),
                    "avg_form_score_recent": round(s.avg_score_recent)
                    if s.avg_score_recent
                    else None,
                    "most_common_fault": s.most_common_fault,
                    "days_since_last_session": (now - _aware(s.last_session_at)).days
                    if s.last_session_at
                    else None,
                    "trend": s.trend,
                    "attention": [
                        ATTENTION_LABELS[AttentionReason(r)] for r in s.attention_reasons
                    ],
                }
            )
        return {"patients": rows}

    return _with_db(run)


@tool
def list_attention_patients(config: RunnableConfig) -> dict:
    """List only the patients currently flagged for attention (low adherence, low form score,
    inactive, or declining), with the reasons."""
    rows = list_roster.invoke({}, config=config)["patients"]
    return {
        "flagged": [
            {"patient": r["patient"], "reasons": r["attention"]} for r in rows if r["attention"]
        ]
    }


@tool
def get_patient_summary(patient: str, config: RunnableConfig, window_days: Window = 28) -> dict:
    """Summary for one patient over the last `window_days` (7, 28 or 90): sessions, adherence %,
    average form score (0-100), average range of motion (% of target), trend, fault counts (number
    of reps with each fault), days since last session, week of program, attention flags.
    `patient` is a token like PAT-7F3K."""
    pt_id = _pt(config)

    def run(db: Session) -> dict:
        pid = resolve(db, pt_id, patient)
        return _summary(db, pid, patient.upper().lstrip("@"), window_days) if pid else NOT_ON_ROSTER

    return _with_db(run)


def _pick_session(recs: list[SessionRecord], session_number: int | Literal["latest"]):
    if not recs:
        return None, None
    if session_number == "latest":
        return len(recs), recs[-1]
    n = int(session_number)
    return (n, recs[n - 1]) if 1 <= n <= len(recs) else (None, None)


@tool
def get_session(
    patient: str, config: RunnableConfig, session_number: int | Literal["latest"] = "latest"
) -> dict:
    """One session for a patient: form score, range of motion %, reps done/prescribed, faults on
    each rep, and the tip the patient was shown. Sessions are numbered from 1 (oldest);
    use "latest" for the most recent."""
    pt_id = _pt(config)

    def run(db: Session) -> dict:
        pid = resolve(db, pt_id, patient)
        if not pid:
            return NOT_ON_ROSTER
        recs = _sessions(db, pid)
        n, rec = _pick_session(recs, session_number)
        if rec is None:
            return {"error": "no_such_session", "sessions_total": len(recs)}
        tip = latest_tip(db, rec.id)
        return {
            "patient": patient.upper().lstrip("@"),
            "session_number": n,
            "sessions_total": len(recs),
            "days_ago": (utcnow() - _aware(rec.started_at)).days,
            "form_score": round(rec.form_score),
            "avg_rom_pct": round(rec.avg_rom_pct * 100),
            "reps_completed": rec.reps_completed,
            "reps_prescribed": rec.reps_prescribed,
            "duration_s": round(rec.duration_s),
            "rep_faults": [
                {"rep": r.index + 1, "faults": r.faults}
                for r in sorted(rec.reps, key=lambda r: r.index)
            ],
            "tip_shown_to_patient": tip.text if tip else None,
        }

    return _with_db(run)


@tool
def get_rep_breakdown(
    patient: str, config: RunnableConfig, session_number: int | Literal["latest"] = "latest"
) -> dict:
    """Per-rep features for one session: peak elbow angle (deg), range of motion (% of target),
    upper-arm swing (deg from rest), body lean (deg from rest), rep duration (ms), peak forearm
    speed (deg/s), faults, and rep score. Use to compare early vs late reps (fatigue)."""
    pt_id = _pt(config)

    def run(db: Session) -> dict:
        pid = resolve(db, pt_id, patient)
        if not pid:
            return NOT_ON_ROSTER
        recs = _sessions(db, pid)
        n, rec = _pick_session(recs, session_number)
        if rec is None:
            return {"error": "no_such_session", "sessions_total": len(recs)}
        return {
            "patient": patient.upper().lstrip("@"),
            "session_number": n,
            "reps": [
                {
                    "rep": r.index + 1,
                    "peak_elbow_deg": round(r.peak_elbow_deg, 1),
                    "rom_pct": round(r.rom_pct * 100),
                    "upper_arm_swing_deg": round(r.upper_arm_tilt_dev_deg, 1),
                    "body_lean_deg": None
                    if r.waist_tilt_dev_deg is None
                    else round(r.waist_tilt_dev_deg, 1),
                    "duration_ms": r.duration_ms,
                    "forearm_peak_speed_dps": round(r.forearm_peak_gyro_dps),
                    "faults": r.faults,
                    "score": round(r.score),
                }
                for r in sorted(rec.reps, key=lambda r: r.index)
            ],
        }

    return _with_db(run)


Metric = Literal[
    "form_score",
    "rom_pct",
    "adherence",
    "fault:upper_arm_swing",
    "fault:incomplete_rom",
    "fault:incomplete_extension",
    "fault:too_fast",
    "fault:body_lean",
]


def _series(db: Session, pid: str, metric: str, window_days: int) -> list[dict]:
    now = utcnow()
    recs = _sessions(db, pid)
    numbered = [
        (i + 1, r)
        for i, r in enumerate(recs)
        if _aware(r.started_at) >= now - timedelta(days=window_days)
    ]
    if metric == "adherence":
        p = db.get(Patient, pid)
        per_week = get_prescription(db, p).sessions_per_week
        weeks = Counter(week_of_program(p, _aware(r.started_at)) for _, r in numbered)
        return [
            {
                "week_of_program": w,
                "sessions": c,
                "adherence_pct": min(100, round(c / per_week * 100)),
            }
            for w, c in sorted(weeks.items())
        ]
    out = []
    for n, r in numbered:
        if metric == "form_score":
            v = round(r.form_score)
        elif metric == "rom_pct":
            v = round(r.avg_rom_pct * 100)
        else:
            fault = metric.split(":", 1)[1]
            v = sum(1 for rep in r.reps if fault in rep.faults)
        out.append({"session_number": n, "days_ago": (now - _aware(r.started_at)).days, "value": v})
    return out[-40:]


@tool
def get_trend(
    patient: str, metric: Metric, config: RunnableConfig, window_days: Window = 28
) -> dict:
    """Time series for one patient over `window_days`. metric: form_score (0-100 per session),
    rom_pct (% of target per session), adherence (% per program week), or fault:<type> (number of
    reps with that fault per session)."""
    pt_id = _pt(config)

    def run(db: Session) -> dict:
        pid = resolve(db, pt_id, patient)
        if not pid:
            return NOT_ON_ROSTER
        return {
            "patient": patient.upper().lstrip("@"),
            "metric": metric,
            "window_days": window_days,
            "points": _series(db, pid, metric, window_days),
        }

    return _with_db(run)


@tool
def compare_patients(
    patients: list[str],
    metric: Literal["form_score", "rom_pct", "adherence"],
    config: RunnableConfig,
    window_days: Window = 28,
) -> dict:
    """Compare up to 10 patients (tokens) on one metric over `window_days`: average form score,
    average range of motion %, or adherence %."""
    pt_id = _pt(config)

    def run(db: Session) -> dict:
        rows = []
        for tok in patients[:10]:
            pid = resolve(db, pt_id, tok)
            if not pid:
                rows.append({"patient": tok, **NOT_ON_ROSTER})
                continue
            s = _summary(db, pid, tok.upper().lstrip("@"), window_days)
            key = {
                "form_score": "avg_form_score_window",
                "rom_pct": "avg_rom_pct_window",
                "adherence": "adherence_28d_pct" if window_days >= 28 else "adherence_7d_pct",
            }[metric]
            rows.append(
                {
                    "patient": s["patient"],
                    metric: s[key],
                    "sessions_in_window": s["sessions_in_window"],
                }
            )
        return {"metric": metric, "window_days": window_days, "rows": rows}

    return _with_db(run)


@tool("get_prescription")
def get_prescription_tool(patient: str, config: RunnableConfig) -> dict:
    """A patient's current prescription: exercise, limb, sessions per week, reps per set, target
    range of motion (deg), and week of program."""
    pt_id = _pt(config)

    def run(db: Session) -> dict:
        pid = resolve(db, pt_id, patient)
        if not pid:
            return NOT_ON_ROSTER
        p = db.get(Patient, pid)
        rx = get_prescription(db, p)
        return {
            "patient": patient.upper().lstrip("@"),
            "exercise": rx.exercise,
            "limb": rx.limb,
            "sessions_per_week": rx.sessions_per_week,
            "reps_per_set": rx.reps_per_set,
            "target_rom_deg": rx.target_rom_deg,
            "week_of_program": week_of_program(p, utcnow()),
        }

    return _with_db(run)


@tool
def find_patients_by_change(
    change: Literal["score_drop", "adherence_drop", "prescription_increase"],
    config: RunnableConfig,
    window_days: Literal[7, 14, 28] = 14,
) -> dict:
    """Find patients whose numbers changed: score_drop (average form score in the last
    `window_days` vs the window before), adherence_drop (sessions in the last window vs the one
    before). Returns before/after numbers. prescription_increase is not tracked yet."""
    pt_id = _pt(config)
    if change == "prescription_increase":
        return {"error": "not_available", "detail": "Prescription history is not stored yet."}

    def run(db: Session) -> dict:
        now = utcnow()
        cut, start = now - timedelta(days=window_days), now - timedelta(days=2 * window_days)
        rows = []
        for e in roster(db, pt_id)[:MAX_LIST]:
            recs = _sessions(db, e.patient_id)
            before = [r for r in recs if start <= _aware(r.started_at) < cut]
            after = [r for r in recs if _aware(r.started_at) >= cut]
            if change == "score_drop":
                if not before or not after:
                    continue
                b = sum(r.form_score for r in before) / len(before)
                a = sum(r.form_score for r in after) / len(after)
                if a < b - 3:
                    rows.append(
                        {
                            "patient": e.token,
                            "avg_score_before": round(b),
                            "avg_score_after": round(a),
                        }
                    )
            elif len(after) < len(before):
                rows.append(
                    {
                        "patient": e.token,
                        "sessions_before": len(before),
                        "sessions_after": len(after),
                    }
                )
        return {"change": change, "window_days": window_days, "matches": rows}

    return _with_db(run)


TOOLS = [
    list_roster,
    list_attention_patients,
    get_patient_summary,
    get_session,
    get_rep_breakdown,
    get_trend,
    compare_patients,
    get_prescription_tool,
    find_patients_by_change,
]

STATUS_TEXT = {
    "list_roster": "Looking over your roster",
    "list_attention_patients": "Checking who's flagged",
    "get_patient_summary": "Pulling {patient}'s summary",
    "get_session": "Opening {patient}'s session",
    "get_rep_breakdown": "Going through {patient}'s reps",
    "get_trend": "Checking {patient}'s trend",
    "compare_patients": "Comparing patients",
    "get_prescription": "Checking {patient}'s prescription",
    "find_patients_by_change": "Looking for changes across your roster",
}
