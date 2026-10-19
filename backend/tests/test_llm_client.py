"""OpenAIClient behaviour without network calls: the SDK client is swapped for a stub."""

from types import SimpleNamespace

import openai
import pytest

from app.ai.llm_client import DisabledClient, LLMError, OpenAIClient, get_llm_client
from app.ai.payload import build_tip_payload
from app.ai.tips import TipText
from app.config import Settings

PAYLOAD = build_tip_payload(
    session_number=3,
    week_of_program=1,
    reps_completed=10,
    reps_prescribed=10,
    form_score=82,
    avg_rom_pct=0.93,
    fault_counts={"upper_arm_swing": 3},
    trend="steady",
    days_since_last_session=1,
)


class StubResponses:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.result


def client_with(responses: StubResponses) -> OpenAIClient:
    c = OpenAIClient(api_key="test-key", model="gpt-5.4-mini")
    c._client = SimpleNamespace(responses=responses)
    return c


def test_parses_structured_output_and_sends_only_payload():
    stub = StubResponses(
        SimpleNamespace(output_parsed=TipText(tip="Elbow in."), status="completed")
    )
    out = client_with(stub).generate_structured(system="sys", payload=PAYLOAD, output=TipText)
    assert out.tip == "Elbow in."
    call = stub.calls[0]
    assert call["model"] == "gpt-5.4-mini"
    assert call["text_format"] is TipText
    assert call["input"] == PAYLOAD.model_dump_json()
    assert call["store"] is False


def test_refusal_or_incomplete_raises_llm_error():
    stub = StubResponses(SimpleNamespace(output_parsed=None, status="incomplete"))
    with pytest.raises(LLMError):
        client_with(stub).generate_structured(system="s", payload=PAYLOAD, output=TipText)


def test_api_errors_become_llm_error():
    stub = StubResponses(error=openai.APIConnectionError(request=None))
    with pytest.raises(LLMError):
        client_with(stub).generate_structured(system="s", payload=PAYLOAD, output=TipText)


def test_provider_selection():
    assert isinstance(get_llm_client(Settings(ai_enabled=False)), DisabledClient)
    on = Settings(ai_enabled=True, llm_provider="openai", openai_api_key="k")
    assert isinstance(get_llm_client(on), OpenAIClient)
