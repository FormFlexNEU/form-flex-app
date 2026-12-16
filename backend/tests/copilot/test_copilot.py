"""Copilot: tool authz, scrubber, guardrails, canary de-identification, graph flow, threads.

Uses a scripted fake chat model, so no API key is needed.
"""

import json
import logging
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.memory import InMemorySaver

from app.copilot import api as copilot_api
from app.copilot import graph as graph_mod
from app.copilot.guardrails import DRAFT_LABEL, SAFE_IDENTIFIER, SAFE_POLICY, check
from app.copilot.pseudonyms import RosterEntry, token_for
from app.copilot.scrubber import scrub
from app.copilot.tools import TOOLS, get_patient_summary, list_roster
from app.datasource import MockSource
from app.models import PatientIdentity, User
from tests.conftest import auth

CANARY_NAME = "Zebulon Qwertyfrank"
CANARY_EMAIL = "canary-7f3a@leak.example"


class FakeModel(BaseChatModel):
    """Returns scripted replies in order and records every prompt it was sent."""

    script: list[Any]
    seen: list[str] = []

    @property
    def _llm_type(self) -> str:
        return "fake"

    def bind_tools(self, tools, **kw):
        return self

    def _generate(
        self, messages: list[BaseMessage], stop=None, run_manager=None, **kw
    ) -> ChatResult:
        self.seen.append("\n".join(str(m.content) for m in messages))
        reply = self.script.pop(0)
        msg = reply(messages) if callable(reply) else reply
        return ChatResult(generations=[ChatGeneration(message=msg)])


def _call(name: str, **args) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": str(uuid4())}])


def _use(monkeypatch, model: FakeModel):
    graph = graph_mod.build_graph(model, checkpointer=InMemorySaver())
    monkeypatch.setattr(graph_mod, "default_graph", lambda: graph)
    copilot_api._threads.clear()
    copilot_api._hits.clear()


def _ask(client, uid: str, message: str, thread_id: str | None = None) -> dict:
    r = client.post(
        "/copilot/query", json={"message": message, "thread_id": thread_id}, headers=auth(uid)
    )
    assert r.status_code == 200, r.text
    events = {}
    for block in r.text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.setdefault(lines["event"], []).append(json.loads(lines["data"]))
    return events


def _pt_id(db, uid: str) -> str:
    return db.query(User).filter_by(auth_uid=uid).one().id


def _upload(client, uid="patient-a"):
    body = {
        "id": str(uuid4()),
        "started_at": datetime.now(UTC).isoformat(),
        "device_id": None,
        "source": "mock",
        "reps_prescribed": 10,
        "events": [e.model_dump() for e in MockSource("elbow_flare", seed=5).next_session(10)],
    }
    assert client.post("/sessions", json=body, headers=auth(uid)).status_code in (200, 201)


# ---- Tools ---------------------------------------------------------------------------


def test_tools_only_see_own_roster(world, db):
    pt_a = _pt_id(db, "pt-a")
    cfg = {"configurable": {"pt_id": pt_a}}
    rows = list_roster.invoke({}, config=cfg)["patients"]
    assert [r["patient"] for r in rows] == [token_for(world["a"])]
    # PT A asking for PT B's patient: same error as a token that doesn't exist
    foreign = get_patient_summary.invoke({"patient": token_for(world["b"])}, config=cfg)
    unknown = get_patient_summary.invoke({"patient": "PAT-ZZZZ"}, config=cfg)
    assert foreign == unknown == {"error": "patient_not_on_roster"}


def test_tools_need_pt_from_config(world):
    with pytest.raises(ValueError):
        list_roster.invoke({}, config={"configurable": {}})


def test_model_cannot_pass_pt_id():
    for t in TOOLS:
        assert "pt_id" not in t.tool_call_schema.model_json_schema().get("properties", {})


# ---- Scrubber ------------------------------------------------------------------------


ROSTER = [
    RosterEntry("PAT-AAAA", "1", "Alex Kim"),
    RosterEntry("PAT-BBBB", "2", "Alex Moore"),
    RosterEntry("PAT-CCCC", "3", "Priya Shah"),
]


def test_scrubber_names_and_contacts():
    r = scrub("Brief on Priya, email priya@x.com or call 415-555-0199", ROSTER)
    assert "Priya" not in r.text and "PAT-CCCC" in r.text
    assert "priya@x.com" not in r.text and "555" not in r.text
    assert set(r.removed) >= {"email", "phone"}


def test_scrubber_full_name_then_ambiguous_first_name():
    assert "PAT-BBBB" in scrub("How is Alex Moore doing?", ROSTER).text
    assert scrub("How is Alex doing?", ROSTER).ambiguous == ["Alex"]


# ---- Guardrails ----------------------------------------------------------------------


def test_guardrails():
    assert check("PAT-CCCC is steady.", "q", ROSTER).outcome == "pass"
    assert check("Priya Shah is steady.", "q", ROSTER).text == SAFE_IDENTIFIER
    assert check("PAT-ZZZZ is steady.", "q", ROSTER).outcome == "foreign_token"
    assert check("I recommend you increase the weight.", "q", ROSTER).text == SAFE_POLICY
    assert check("Try ibuprofen after sessions.", "q", ROSTER).text == SAFE_POLICY
    assert check("Whether to increase weight is your call.", "q", ROSTER).outcome == "pass"
    # Session ranges and score lists are not phone numbers
    assert check("PAT-CCCC: sessions 31-35 (94, 81).", "q", ROSTER).outcome == "pass"
    assert check("Call (415) 555-0199.", "q", ROSTER).text == SAFE_IDENTIFIER
    drafted = check("PAT-CCCC completed 4 sessions.", "Draft a note for PAT-CCCC", ROSTER)
    assert drafted.text.startswith(f"**{DRAFT_LABEL}**")


# ---- End to end through the API ------------------------------------------------------


@pytest.fixture
def canary(world, db, client):
    ident = db.get(PatientIdentity, world["a"])
    ident.name, ident.contact = CANARY_NAME, CANARY_EMAIL
    db.commit()
    _upload(client)
    return world


def test_canary_never_reaches_model_or_logs(canary, client, monkeypatch, caplog):
    tok = token_for(canary["a"])
    model = FakeModel(
        script=[
            _call("get_patient_summary", patient=tok),
            _call("get_session", patient=tok),
            AIMessage(content=f"{tok} has a steady form score."),
        ]
    )
    _use(monkeypatch, model)
    with caplog.at_level(logging.DEBUG):
        ev = _ask(client, "pt-a", f"Brief on {CANARY_NAME}, contact {CANARY_EMAIL}")
    assert ev["answer"][0]["text"] == f"{tok} has a steady form score."
    sent = "\n".join(model.seen)
    assert tok in sent  # the name was replaced with the token
    for needle in (CANARY_NAME, "Zebulon", "Qwertyfrank", CANARY_EMAIL, canary["a"]):
        assert needle not in sent, f"{needle!r} reached the model"
        assert needle not in caplog.text, f"{needle!r} reached the logs"


def test_answer_with_name_is_blocked(canary, client, monkeypatch):
    _use(monkeypatch, FakeModel(script=[AIMessage(content=f"{CANARY_NAME} is doing fine.")]))
    assert _ask(client, "pt-a", "how is everyone?")["answer"][0]["text"] == SAFE_IDENTIFIER


def test_threads_are_owned_and_follow_ups_work(world, client, monkeypatch):
    tok = token_for(world["a"])
    model = FakeModel(
        script=[AIMessage(content=f"{tok} first."), AIMessage(content=f"{tok} second.")]
    )
    _use(monkeypatch, model)
    tid = _ask(client, "pt-a", "hi")["answer"][0]["thread_id"]
    _ask(client, "pt-a", "and again?", thread_id=tid)
    assert f"{tok} first." in model.seen[-1]  # history carried into the follow-up
    # PT B can't read, continue or delete PT A's thread
    assert client.get(f"/copilot/threads/{tid}", headers=auth("pt-b")).status_code == 404
    r = client.post("/copilot/query", json={"message": "x", "thread_id": tid}, headers=auth("pt-b"))
    assert r.status_code == 404
    assert client.delete(f"/copilot/threads/{tid}", headers=auth("pt-b")).status_code == 404
    assert [t["id"] for t in client.get("/copilot/threads", headers=auth("pt-a")).json()] == [tid]
    assert client.delete(f"/copilot/threads/{tid}", headers=auth("pt-a")).status_code == 204


def test_foreign_token_in_question_is_refused(world, client, monkeypatch):
    model = FakeModel(script=[])
    _use(monkeypatch, model)
    ev = _ask(client, "pt-a", f"Show me {token_for(world['b'])}")
    assert "own roster" in ev["answer"][0]["text"] and model.seen == []


def test_patients_cannot_use_copilot(world, client):
    assert (
        client.post("/copilot/query", json={"message": "hi"}, headers=auth("patient-a")).status_code
        == 403
    )


def test_kill_switch(world, client, monkeypatch):
    monkeypatch.setattr(
        copilot_api, "get_settings", lambda: type("S", (), {"copilot_enabled": False})()
    )
    assert client.get("/copilot/threads", headers=auth("pt-a")).status_code == 404


def test_provider_error_is_friendly(world, client, monkeypatch):
    def boom(_):
        raise RuntimeError("provider down")

    _use(monkeypatch, FakeModel(script=[boom]))
    ev = _ask(client, "pt-a", "hi")
    assert ev["error"][0]["code"] == "provider_error"
