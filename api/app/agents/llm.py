"""Which model each role talks to: Claude, Gemini, or the scripted FakeLLM.

Callers ask by role: `chat` (the Planner), `source` (the Sourcer), `write` (the Writer) and
`calls` (single structured calls). `LLM` picks the provider for every role, and `LLM_CHAT`,
`LLM_SOURCE`, `LLM_WRITE` and `LLM_CALLS` override it per role.

A role's tool loop (`stream`) runs on that role's provider, and every structured call
(`structured`) runs on the `calls` provider, whichever role makes it. So `LLM=anthropic` with
`LLM_CALLS=gemini` keeps chat and drafting on Claude and moves brief parsing, scoring and reply
classification to Gemini.

Tests and `make e2e` run with `LLM=fake`, which makes every role fake; production refuses it
(`Settings.production_errors`).
"""

from collections.abc import AsyncIterator
from functools import lru_cache

from pydantic import BaseModel

from app.agents.runtime import (
    AgentLLM,
    Effort,
    Msg,
    StreamItem,
    Structured,
    SystemBlock,
    Tool,
)
from app.settings import LLMProvider, LLMRole, get_settings


@lru_cache
def _claude(api_key: str, model: str) -> AgentLLM:
    from app.agents.claude import ClaudeLLM

    return ClaudeLLM(api_key=api_key, model=model)


@lru_cache
def _gemini(api_key: str, model: str) -> AgentLLM:
    from app.agents.gemini import GeminiLLM

    return GeminiLLM(api_key=api_key, model=model)


def provider_llm(provider: LLMProvider) -> AgentLLM:
    """The model behind one provider, with the configured key and model name."""
    settings = get_settings()
    if provider == "fake":
        from app.agents.fake import FakeLLM

        return FakeLLM()
    if provider == "gemini":
        return _gemini(settings.gemini_api_key, settings.gemini_model)
    return _claude(settings.anthropic_api_key, settings.anthropic_model)


class RoutedLLM(AgentLLM):
    """Streams on one model and makes structured calls on another."""

    def __init__(self, *, turns: AgentLLM, calls: AgentLLM) -> None:
        self.turns = turns
        self.calls = calls

    def stream(
        self,
        *,
        system: list[SystemBlock],
        history: list[Msg],
        tools: list[Tool],
        effort: Effort,
    ) -> AsyncIterator[StreamItem]:
        return self.turns.stream(system=system, history=history, tools=tools, effort=effort)

    async def structured(
        self,
        *,
        name: str,
        system: str,
        user: str,
        schema: type[BaseModel],
        effort: Effort,
    ) -> Structured:
        return await self.calls.structured(
            name=name, system=system, user=user, schema=schema, effort=effort
        )


def llm_for(role: LLMRole) -> AgentLLM:
    """The model for one role: its turns on the role's provider, structured calls on the
    `calls` provider. One object when both are the same provider."""
    settings = get_settings()
    turns = settings.provider_for(role)
    calls = settings.provider_for("calls")
    if turns == calls:
        return provider_llm(turns)
    return RoutedLLM(turns=provider_llm(turns), calls=provider_llm(calls))


def default_llm(role: LLMRole = "chat") -> AgentLLM:
    return llm_for(role)


def get_llm() -> AgentLLM:
    """FastAPI dependency for chat turns; tests override it with a scripted FakeLLM."""
    return llm_for("chat")
