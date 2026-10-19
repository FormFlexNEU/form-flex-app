"""LLMClient interface (FR-A-10). All model calls go through here so the provider is a config
switch. Server-side only (FR-A-03).
"""

import logging
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from app.config import Settings

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class LLMClient(Protocol):
    def generate_structured(self, *, system: str, payload: BaseModel, output: type[T]) -> T:
        """One structured call. `payload` must be an allowlist model from app.ai.payload."""
        ...

    def call_with_tools(self, *, system: str, messages: list[dict], tools: list[dict]) -> dict:
        """Tool-calling entry point for the stretch PT copilot (FR-A-07)."""
        ...


class DisabledClient:
    """Used when AI is off. Callers fall back to rule-based output (FR-A-02)."""

    def generate_structured(self, *, system: str, payload: BaseModel, output: type[T]) -> T:
        raise LLMError("AI disabled")

    def call_with_tools(self, *, system: str, messages: list[dict], tools: list[dict]) -> dict:
        raise LLMError("AI disabled")


class OpenAIClient:
    """Responses API with Structured Outputs.

    `store=False` keeps the request/response out of OpenAI's stored-responses history. Retention
    and training-use terms still need written confirmation before any real data (DEID-07).
    """

    def __init__(self, api_key: str, model: str):
        import openai

        self._openai = openai
        self._client = openai.OpenAI(api_key=api_key or None, max_retries=1, timeout=15.0)
        self._model = model

    def generate_structured(self, *, system: str, payload: BaseModel, output: type[T]) -> T:
        try:
            response = self._client.responses.parse(
                model=self._model,
                instructions=system,
                input=payload.model_dump_json(),
                text_format=output,
                reasoning={"effort": "low"},
                max_output_tokens=1024,
                store=False,
            )
        except (self._openai.OpenAIError, ValidationError) as exc:
            raise LLMError(f"LLM call failed: {type(exc).__name__}") from exc

        # None covers refusals and incomplete responses (e.g. hit max_output_tokens).
        if response.output_parsed is None:
            raise LLMError(f"No usable output (status={response.status})")
        return response.output_parsed

    def call_with_tools(self, *, system: str, messages: list[dict], tools: list[dict]) -> dict:
        raise NotImplementedError("PT copilot is a stretch goal (Phase 9, LangGraph)")


class AnthropicClient:
    def __init__(self, api_key: str, model: str):
        import anthropic

        self._anthropic = anthropic
        self._client = anthropic.Anthropic(api_key=api_key or None, max_retries=1, timeout=15.0)
        self._model = model

    def generate_structured(self, *, system: str, payload: BaseModel, output: type[T]) -> T:
        try:
            response = self._client.messages.parse(
                model=self._model,
                max_tokens=1024,
                system=system,
                output_config={"effort": "low"},
                messages=[{"role": "user", "content": payload.model_dump_json()}],
                output_format=output,
            )
        except (self._anthropic.APIError, ValidationError) as exc:
            raise LLMError(f"LLM call failed: {type(exc).__name__}") from exc

        if response.stop_reason == "refusal" or response.parsed_output is None:
            raise LLMError(f"No usable output (stop_reason={response.stop_reason})")
        return response.parsed_output

    def call_with_tools(self, *, system: str, messages: list[dict], tools: list[dict]) -> dict:
        raise NotImplementedError("PT copilot is a stretch goal (Phase 9, LangGraph)")


def get_llm_client(settings: Settings) -> LLMClient:
    if not settings.ai_enabled or settings.llm_provider == "none":
        return DisabledClient()
    if settings.llm_provider == "openai":
        return OpenAIClient(settings.openai_api_key, settings.llm_model)
    if settings.llm_provider == "anthropic":
        return AnthropicClient(settings.anthropic_api_key, settings.llm_model)
    raise ValueError(f"Unknown LLM provider {settings.llm_provider}")
