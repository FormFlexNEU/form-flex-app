"""DEID-08: canary identifiers must never reach an LLM payload or a log line."""

import logging
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.ai.llm_client import LLMError
from app.ai.payload import TipPayload
from app.ai.tips import TipText
from app.datasource import MockSource
from app.models import PatientIdentity
from app.routers import patients as patients_router
from app.routers import sessions as sessions_router
from tests.conftest import auth

CANARY_NAME = "Zebulon Qwertyfrank"
CANARY_EMAIL = "canary-7f3a@leak.example"


class RecordingLLM:
    def __init__(self, reply: str = "Keep your elbow close to your side."):
        self.payloads: list[str] = []
        self.reply = reply

    def generate_structured(self, *, system, payload, output):
        self.payloads.append(system + payload.model_dump_json())
        if output is TipText:
            return output(tip=self.reply)
        return output(summary=self.reply)

    def call_with_tools(self, **_):
        raise LLMError("unused")


@pytest.fixture
def canary_world(world, db, monkeypatch):
    ident = db.get(PatientIdentity, world["a"])
    ident.name, ident.contact = CANARY_NAME, CANARY_EMAIL
    db.commit()
    llm = RecordingLLM()
    monkeypatch.setattr(sessions_router, "get_llm_client", lambda _s: llm)
    monkeypatch.setattr(patients_router, "get_llm_client", lambda _s: llm)
    return world, llm


def _upload(client, persona="elbow_flare"):
    body = {
        "id": str(uuid4()),
        "started_at": datetime.now(UTC).isoformat(),
        "device_id": None,
        "source": "mock",
        "reps_prescribed": 10,
        "events": [e.model_dump() for e in MockSource(persona, seed=5).next_session(10)],
    }
    return client.post("/sessions", json=body, headers=auth("patient-a")).json()["session"]["id"]


def _assert_clean(text: str, world, *, payload: bool):
    needles = [CANARY_NAME, "Zebulon", "Qwertyfrank", CANARY_EMAIL, "patient-a", "pt-a"]
    if payload:
        # Pseudonymous IDs may appear in request logs, but never in what the LLM sees.
        needles.append(world["a"])
    for needle in needles:
        assert needle not in text, f"identifier {needle!r} leaked"


def test_tip_payload_and_logs_are_deidentified(client, canary_world, caplog):
    world, llm = canary_world
    caplog.set_level(logging.DEBUG)
    sid = _upload(client)
    r = client.post(f"/sessions/{sid}/tip", headers=auth("patient-a"))
    assert r.json()["source"] == "ai"
    assert llm.payloads
    for p in llm.payloads:
        _assert_clean(p, world, payload=True)
        assert sid not in p
    _assert_clean(caplog.text, world, payload=False)


def test_weekly_summary_payload_is_deidentified(client, canary_world, caplog):
    world, llm = canary_world
    caplog.set_level(logging.DEBUG)
    _upload(client)
    r = client.get(f"/patients/{world['a']}/weekly-summary", headers=auth("pt-a"))
    assert r.status_code == 200
    for p in llm.payloads:
        _assert_clean(p, world, payload=True)
    _assert_clean(caplog.text, world, payload=False)


def test_output_with_identifier_falls_back_to_rule(client, canary_world):
    _, llm = canary_world
    llm.reply = f"Nice work {CANARY_NAME}, keep your elbow in."
    sid = _upload(client)
    tip = client.post(f"/sessions/{sid}/tip", headers=auth("patient-a")).json()
    assert tip["source"] == "rule" and CANARY_NAME not in tip["text"]


def test_payload_rejects_unlisted_fields():
    with pytest.raises(ValidationError):
        TipPayload(
            session_number=1,
            week_of_program=1,
            reps_completed=10,
            reps_prescribed=10,
            form_score=90,
            avg_rom_pct=95,
            fault_counts=[],
            trend="steady",
            name="Someone",
        )  # type: ignore[call-arg]


def test_ai_disabled_returns_rule_tip(client, world):
    sid = _upload(client)
    tip = client.post(f"/sessions/{sid}/tip", headers=auth("patient-a")).json()
    assert tip["source"] == "rule"


@pytest.mark.parametrize(
    "text, safe",
    [
        ("Completed 4 of 5 prescribed sessions this week.", True),
        ("Keep your elbow tucked by your side.", True),
        ("You may need a diagnosis from a doctor.", False),
        ("Take ibuprofen before your set.", False),
        ("Ask about a higher dose of your medication.", False),
        ("Email me at someone@example.com", False),
    ],
)
def test_output_guard(text, safe):
    from app.ai.guards import is_safe_output

    assert is_safe_output(text, max_len=800) is safe
