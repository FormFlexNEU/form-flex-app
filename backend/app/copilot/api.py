"""Copilot API (COPILOT_SPEC 6): POST /copilot/query (SSE), threads, roster tokens.

Order of operations for a query: auth (PT role) -> kill switch -> rate limit -> length limit ->
thread ownership -> scrub input -> agent (status events as tools run) -> output guardrail ->
answer. pt_id always comes from the verified token.
"""

import asyncio
import json
import logging
import time
import uuid
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.errors import GraphRecursionError
from pydantic import BaseModel, Field

from app.auth import CurrentUser, require_role
from app.config import get_settings
from app.copilot import graph as graph_mod
from app.copilot.guardrails import check
from app.copilot.pseudonyms import TOKEN_RE, roster
from app.copilot.scrubber import scrub
from app.copilot.tools import STATUS_TEXT
from app.db import SessionLocal

log = logging.getLogger("formflex.copilot")
router = APIRouter(prefix="/copilot", tags=["copilot"])


# ---- Models ------------------------------------------------------------------------------


class QueryIn(BaseModel):
    thread_id: str | None = None
    message: str = Field(min_length=1, max_length=1000)
    mentions: list[str] = Field(default_factory=list, max_length=20)


class ThreadOut(BaseModel):
    id: str
    created_at: datetime
    preview: str


class RosterTokenOut(BaseModel):
    token: str
    patient_id: str
    name: str


# ---- Threads and rate limits (in memory for the demo; Postgres in the full build) ----------


@dataclass
class Thread:
    id: str
    pt_id: str
    created_at: datetime
    preview: str
    messages: list[dict] = field(default_factory=list)  # {role, text}, de-identified (tokens)


_threads: dict[str, Thread] = {}
_hits: dict[str, deque[float]] = defaultdict(deque)


def _rate_ok(pt_id: str) -> bool:
    s = get_settings()
    q, now = _hits[pt_id], time.monotonic()
    while q and now - q[0] > s.copilot_rate_window_s:
        q.popleft()
    if len(q) >= s.copilot_rate_limit:
        return False
    q.append(now)
    return True


def _enabled() -> None:
    if not get_settings().copilot_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Copilot is turned off")


def _owned(thread_id: str, pt_id: str) -> Thread:
    t = _threads.get(thread_id)
    if t is None or t.pt_id != pt_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Thread not found")
    return t


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


# ---- Endpoints ---------------------------------------------------------------------------


@router.get("/roster", response_model=list[RosterTokenOut])
def roster_tokens(user: CurrentUser = Depends(require_role("pt"))):
    """Token -> name map for this PT's own roster, so the UI can show names (7.4)."""
    _enabled()
    db = SessionLocal()
    try:
        return [
            RosterTokenOut(token=e.token, patient_id=e.patient_id, name=e.name)
            for e in roster(db, user.id)
        ]
    finally:
        db.close()


@router.get("/threads", response_model=list[ThreadOut])
def list_threads(user: CurrentUser = Depends(require_role("pt"))):
    _enabled()
    ts = sorted(
        (t for t in _threads.values() if t.pt_id == user.id),
        key=lambda t: t.created_at,
        reverse=True,
    )
    return [ThreadOut(id=t.id, created_at=t.created_at, preview=t.preview) for t in ts]


@router.get("/threads/{thread_id}")
def get_thread(thread_id: str, user: CurrentUser = Depends(require_role("pt"))):
    _enabled()
    return {"id": thread_id, "messages": _owned(thread_id, user.id).messages}


@router.delete("/threads/{thread_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_thread(thread_id: str, user: CurrentUser = Depends(require_role("pt"))):
    _enabled()
    _owned(thread_id, user.id)
    del _threads[thread_id]
    graph_mod.saver().delete_thread(thread_id)


@router.post("/query")
async def query(body: QueryIn, user: CurrentUser = Depends(require_role("pt"))):
    _enabled()
    if not _rate_ok(user.id):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "You've asked a lot of questions in a short time. Please wait a few minutes.",
        )
    thread = _owned(body.thread_id, user.id) if body.thread_id else None
    return StreamingResponse(_run(body, user.id, thread), media_type="text/event-stream")


async def _run(body: QueryIn, pt_id: str, thread: Thread | None) -> AsyncIterator[str]:
    s = get_settings()
    started = time.monotonic()
    db = SessionLocal()
    try:
        entries = roster(db, pt_id)
    finally:
        db.close()

    scrubbed = scrub(body.message, entries)
    if scrubbed.removed:
        yield _sse(
            "status",
            {"text": "Removed contact details from your message before sending it to the AI"},
        )
    if scrubbed.ambiguous:
        names = ", ".join(scrubbed.ambiguous)
        yield _sse(
            "answer",
            {
                "text": f"You have more than one patient named {names}. "
                "Which one? Use @ to pick them.",
                "thread_id": thread.id if thread else None,
            },
        )
        return
    tokens_ok = {e.token for e in entries}
    if any(t not in tokens_ok for t in TOKEN_RE.findall(scrubbed.text)):
        yield _sse(
            "answer",
            {
                "text": "I can only see patients on your own roster.",
                "thread_id": thread.id if thread else None,
            },
        )
        return

    if thread is None:
        thread = Thread(
            id=str(uuid.uuid4()),
            pt_id=pt_id,
            created_at=datetime.now(UTC),
            preview=scrubbed.text[:80],
        )
        _threads[thread.id] = thread
    thread.messages.append({"role": "user", "text": scrubbed.text})

    config = {
        "configurable": {"thread_id": thread.id, "pt_id": pt_id},
        "recursion_limit": s.copilot_max_steps,
    }
    tools_called: list[str] = []
    answer = ""
    try:
        graph = graph_mod.default_graph()
        async with asyncio.timeout(s.copilot_timeout_s):
            async for update in graph.astream(
                {"messages": [HumanMessage(scrubbed.text)]}, config, stream_mode="updates"
            ):
                for node, out in update.items():
                    for m in (out or {}).get("messages", []):
                        if node == "agent" and isinstance(m, AIMessage):
                            for tc in m.tool_calls:
                                tools_called.append(tc["name"])
                                tmpl = STATUS_TEXT.get(tc["name"], "Checking the data")
                                yield _sse(
                                    "status",
                                    {
                                        "text": tmpl.format(
                                            patient=tc["args"].get("patient", "the patient")
                                        )
                                    },
                                )
                            if not m.tool_calls:
                                answer = (
                                    m.text
                                    if hasattr(m, "text") and isinstance(m.text, str)
                                    else str(m.content)
                                )
    except TimeoutError:
        yield _sse(
            "error", {"code": "timeout", "message": "That took too long. Try a narrower question."}
        )
        _audit(thread.id, pt_id, tools_called, started, "timeout")
        return
    except GraphRecursionError:
        yield _sse(
            "error",
            {
                "code": "step_limit",
                "message": "That question needed too many steps. "
                "Try asking about one patient at a time.",
            },
        )
        _audit(thread.id, pt_id, tools_called, started, "step_limit")
        return
    except Exception:
        log.exception("copilot failure thread=%s", thread.id)
        yield _sse(
            "error",
            {
                "code": "provider_error",
                "message": "The AI is unavailable right now. "
                "The rest of the dashboard still works.",
            },
        )
        _audit(thread.id, pt_id, tools_called, started, "error")
        return

    guarded = check(answer, scrubbed.text, entries)
    thread.messages.append({"role": "assistant", "text": guarded.text})
    _audit(thread.id, pt_id, tools_called, started, guarded.outcome)
    yield _sse("answer", {"text": guarded.text, "thread_id": thread.id})


def _audit(thread_id: str, pt_id: str, tools: list[str], started: float, outcome: str) -> None:
    # De-identified: internal IDs and tool names only, never prompt text or names (7.5).
    log.info(
        "copilot thread=%s pt=%s tools=%s latency_ms=%d outcome=%s",
        thread_id,
        pt_id,
        ",".join(tools) or "-",
        (time.monotonic() - started) * 1000,
        outcome,
    )
