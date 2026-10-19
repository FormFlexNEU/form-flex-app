import os
import tempfile

_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp.name}"
os.environ["AUTH_MODE"] = "dev"
os.environ["AI_ENABLED"] = "false"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Patient, PatientIdentity, Prescription, User  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture
def db():
    with SessionLocal() as s:
        yield s


@pytest.fixture
def client():
    return TestClient(app)


def auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer dev:{uid}"}


@pytest.fixture
def world(db):
    """Two PTs, each with one patient who has a login."""
    ids = {}
    for tag in ("a", "b"):
        pt = User(auth_uid=f"pt-{tag}", role="pt", display_name=f"PT {tag.upper()}")
        db.add(pt)
        db.flush()
        patient = Patient(pt_id=pt.id)
        db.add(patient)
        db.flush()
        user = User(auth_uid=f"patient-{tag}", role="patient")
        db.add(user)
        db.flush()
        db.add(
            PatientIdentity(
                patient_id=patient.id,
                user_id=user.id,
                name=f"Patient {tag.upper()}",
                contact=f"{tag}@example.com",
            )
        )
        db.add(Prescription(patient_id=patient.id))
        ids[tag] = patient.id
    db.commit()
    return ids
