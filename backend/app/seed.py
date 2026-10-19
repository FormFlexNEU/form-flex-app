"""Seed synthetic personas with 6 weeks of history (SRS 5.2). All names are fictional (SEC-03).

    uv run python -m app.seed            # create tables (sqlite) and seed
    uv run python -m app.seed --reset    # drop everything first

Dev logins (AUTH_MODE=dev): `Bearer dev:pt-demo`, `dev:patient-demo`, `dev:admin-demo`.
"""

import argparse
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.datasource.mock import MockSource, Persona
from app.db import Base, SessionLocal, engine
from app.models import Patient, PatientIdentity, Prescription, User
from app.schemas import SessionIngest
from app.services import ingest_session


@dataclass
class SeedPatient:
    name: str
    persona: Persona
    sessions_per_week: float  # actual cadence, may differ from prescription
    days_inactive: int = 0
    worsen: bool = False  # drift toward faults in the last sessions
    auth_uid: str | None = None


SEED: list[SeedPatient] = [
    SeedPatient("Margaret Ellison", Persona("adherer", p_swing=0.15), 5, auth_uid="patient-demo"),
    SeedPatient("Walter Brooks", Persona("low_adherence", p_incomplete=0.45), 1.5),
    SeedPatient("Rosa Delgado", Persona("good"), 5),
    SeedPatient(
        "Harold Nguyen", Persona("declining", p_swing=0.1), 4, days_inactive=6, worsen=True
    ),
    SeedPatient("Evelyn Shaw", Persona("rushed", p_fast=0.35), 4),
]


def seed(reset: bool = False, weeks: int = 6, rng_seed: int = 7) -> None:
    if reset:
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    rng = random.Random(rng_seed)
    now = datetime.now(UTC).replace(hour=10, minute=0, second=0, microsecond=0)

    with SessionLocal() as db:
        if db.query(User).filter_by(auth_uid="pt-demo").first():
            print("Already seeded; use --reset to start over.")
            return
        pt = User(auth_uid="pt-demo", role="pt", display_name="Dr. Jordan Avery")
        db.add_all([pt, User(auth_uid="admin-demo", role="admin", display_name="Team Admin")])
        db.flush()

        for sp in SEED:
            start = (now - timedelta(weeks=weeks)).date()
            patient = Patient(pt_id=pt.id, start_date=start)
            db.add(patient)
            db.flush()
            user_id = None
            if sp.auth_uid:
                user = User(auth_uid=sp.auth_uid, role="patient")
                db.add(user)
                db.flush()
                user_id = user.id
            db.add(
                PatientIdentity(
                    patient_id=patient.id,
                    user_id=user_id,
                    name=sp.name,
                    contact=f"{sp.name.split()[0].lower()}@example.com",
                )
            )
            db.add(
                Prescription(
                    patient_id=patient.id, sessions_per_week=5, reps_per_set=10, target_rom_deg=130
                )
            )
            db.commit()

            source = MockSource(sp.persona, seed=rng.randint(0, 10**6))
            day = now - timedelta(weeks=weeks)
            last_day = now - timedelta(days=sp.days_inactive)
            total_days = (last_day - day).days or 1
            while day <= last_day:
                if rng.random() < sp.sessions_per_week / 7:
                    if sp.worsen:
                        progress = 1 - (last_day - day).days / total_days
                        source.persona = Persona(
                            "worsening",
                            p_swing=0.1 + 0.6 * progress**3,
                            p_incomplete=0.4 * progress**3,
                        )
                    ingest_session(
                        db,
                        patient,
                        SessionIngest(
                            id=UUID(int=rng.getrandbits(128), version=4),
                            started_at=day + timedelta(minutes=rng.randint(0, 600)),
                            source="mock",
                            reps_prescribed=10,
                            events=source.next_session(rng.choice([8, 9, 10, 10, 10])),
                        ),
                    )
                day += timedelta(days=1)
        print(f"Seeded PT + {len(SEED)} patients. Log in with dev:pt-demo / dev:patient-demo.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true")
    seed(reset=parser.parse_args().reset)
