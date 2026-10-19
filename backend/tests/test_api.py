from datetime import UTC, datetime
from uuid import uuid4

from app.datasource import MockSource
from app.models import SessionRecord
from tests.conftest import auth


def session_body(persona="good", sid=None):
    return {
        "id": str(sid or uuid4()),
        "started_at": datetime.now(UTC).isoformat(),
        "source": "mock",
        "reps_prescribed": 10,
        "events": [e.model_dump() for e in MockSource(persona, seed=3).next_session(10)],
    }


def test_ingest_is_idempotent(client, world, db):
    body = session_body()
    first = client.post("/sessions", json=body, headers=auth("patient-a"))
    again = client.post("/sessions", json=body, headers=auth("patient-a"))
    assert first.status_code == 201 and first.json()["created"] is True
    assert again.status_code == 200 and again.json()["created"] is False
    assert db.query(SessionRecord).count() == 1
    assert first.json()["session"]["tip"]["source"] == "rule"


def test_patient_cannot_read_other_patient(client, world):
    """AUTH-10: object-level authorization."""
    sid = client.post("/sessions", json=session_body(), headers=auth("patient-a")).json()[
        "session"
    ]["id"]
    assert client.get(f"/sessions/{sid}", headers=auth("patient-b")).status_code == 404
    assert (
        client.get(f"/patients/{world['a']}/sessions", headers=auth("patient-b")).status_code == 404
    )
    assert client.get(f"/sessions/{sid}", headers=auth("patient-a")).status_code == 200


def test_session_id_collision_across_patients_rejected(client, world):
    sid = uuid4()
    client.post("/sessions", json=session_body(sid=sid), headers=auth("patient-a"))
    r = client.post("/sessions", json=session_body(sid=sid), headers=auth("patient-b"))
    assert r.status_code == 409


def test_pt_sees_only_own_roster(client, world):
    client.post("/sessions", json=session_body("elbow_flare"), headers=auth("patient-a"))
    roster = client.get("/pt/roster", headers=auth("pt-a")).json()
    assert [r["patient_id"] for r in roster["rows"]] == [world["a"]]
    assert roster["caseload_size"] == 1
    assert client.get(f"/patients/{world['b']}/summary", headers=auth("pt-a")).status_code == 404


def test_patient_cannot_use_pt_endpoints(client, world):
    assert client.get("/pt/roster", headers=auth("patient-a")).status_code == 403
    assert client.get("/pt/roster").status_code == 401


def test_pt_adds_patient_and_sets_prescription(client, world):
    r = client.post(
        "/pt/patients",
        headers=auth("pt-a"),
        json={"name": "New Person", "prescription": {"reps_per_set": 12}},
    )
    pid = r.json()["patient_id"]
    r = client.patch(
        f"/patients/{pid}/prescription",
        headers=auth("pt-a"),
        json={"sessions_per_week": 3, "reps_per_set": 12, "target_rom_deg": 120},
    )
    assert r.status_code == 200 and r.json()["target_rom_deg"] == 120


def test_unregistered_device_rejected(client, world):
    body = {**session_body(), "device_id": "hub-unknown"}
    assert client.post("/sessions", json=body, headers=auth("patient-a")).status_code == 403
    client.post("/devices/register", json={"device_id": "hub-0001"}, headers=auth("patient-a"))
    body = {**session_body(), "device_id": "hub-0001"}
    assert client.post("/sessions", json=body, headers=auth("patient-a")).status_code == 201


def test_patient_threshold_override_changes_scoring(client, world):
    r = client.patch(
        "/thresholds",
        headers=auth("pt-a"),
        json={"scope": "patient", "patient_id": world["a"], "values": {"rom_min_pct": 0.99}},
    )
    assert r.status_code == 200 and r.json()["rom_min_pct"] == 0.99
    s = client.post("/sessions", json=session_body(), headers=auth("patient-a")).json()["session"]
    assert any("incomplete_rom" in rep["faults"] for rep in s["reps"])
