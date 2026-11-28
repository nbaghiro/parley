"""Which model the assistant talks to: Claude, or the scripted FakeLLM (`LLM=fake`).

Tests and `make e2e` run with the fake; production refuses to start with it
(`Settings.production_errors`).
"""

from functools import lru_cache

from app.agents.runtime import AgentLLM
from app.settings import get_settings


@lru_cache
def _claude(api_key: str, model: str) -> AgentLLM:
    from app.agents.claude import ClaudeLLM

    return ClaudeLLM(api_key=api_key, model=model)


def default_llm() -> AgentLLM:
    settings = get_settings()
    if settings.llm == "fake":
        from app.agents.fake import FakeLLM

        return FakeLLM()
    return _claude(settings.anthropic_api_key, settings.anthropic_model)


def get_llm() -> AgentLLM:
    """FastAPI dependency; tests override it with a scripted FakeLLM."""
    return default_llm()
