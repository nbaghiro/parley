"""Choosing a model per role (`app.agents.llm`) and the settings behind it."""

from collections.abc import Iterator
from typing import Any

import pytest
from pydantic import BaseModel

from app.agents.claude import ClaudeLLM
from app.agents.fake import FakeLLM
from app.agents.gemini import GeminiLLM
from app.agents.llm import RoutedLLM, get_llm, llm_for
from app.agents.runtime import Effort, Msg, StreamItem, Structured, SystemBlock, Tool, Usage
from app.settings import Settings, get_settings

ROLE_VARS = ("LLM", "LLM_CHAT", "LLM_SOURCE", "LLM_WRITE", "LLM_CALLS")


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    for name in ROLE_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "anthropic-test-key")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test-key")
    get_settings.cache_clear()
    yield monkeypatch
    get_settings.cache_clear()


def use(env: pytest.MonkeyPatch, **values: str) -> None:
    for name, value in values.items():
        env.setenv(name, value)
    get_settings.cache_clear()


def test_one_provider_for_every_role(env: pytest.MonkeyPatch) -> None:
    use(env, LLM="gemini")
    for role in ("chat", "source", "write", "calls"):
        assert isinstance(llm_for(role), GeminiLLM)
    assert isinstance(get_llm(), GeminiLLM)
    use(env, LLM="anthropic")
    assert isinstance(llm_for("write"), ClaudeLLM)
    # Cached per key and model, so every request shares one client.
    assert llm_for("chat") is llm_for("source")


def test_roles_override_the_default(env: pytest.MonkeyPatch) -> None:
    use(env, LLM="anthropic", LLM_CALLS="gemini", LLM_SOURCE="gemini")
    chat = llm_for("chat")
    assert isinstance(chat, RoutedLLM)
    assert isinstance(chat.turns, ClaudeLLM) and isinstance(chat.calls, GeminiLLM)
    assert isinstance(llm_for("source"), GeminiLLM)
    assert isinstance(llm_for("calls"), GeminiLLM)
    settings = get_settings()
    assert settings.provider_for("write") == "anthropic"
    assert settings.providers() == {"anthropic", "gemini"}


def test_a_blank_override_means_unset(env: pytest.MonkeyPatch) -> None:
    use(env, LLM="gemini", LLM_CHAT="")
    assert get_settings().llm_chat is None
    assert isinstance(llm_for("chat"), GeminiLLM)


def test_fake_wins_over_every_override(env: pytest.MonkeyPatch) -> None:
    use(env, LLM="fake", LLM_CHAT="anthropic", LLM_CALLS="gemini")
    for role in ("chat", "source", "write", "calls"):
        assert isinstance(llm_for(role), FakeLLM)
    assert get_settings().providers() == {"fake"}


class Recorder:
    def __init__(self, label: str) -> None:
        self.label = label
        self.calls: list[str] = []

    async def _items(self) -> Any:
        yield self.label

    def stream(
        self, *, system: list[SystemBlock], history: list[Msg], tools: list[Tool], effort: Effort
    ) -> Any:
        self.calls.append("stream")
        return self._items()

    async def structured(
        self, *, name: str, system: str, user: str, schema: type[BaseModel], effort: Effort
    ) -> Structured:
        self.calls.append(f"structured:{name}")
        return Structured({"from": self.label}, Usage())


async def test_routed_streams_on_one_model_and_calls_the_other() -> None:
    turns, calls = Recorder("turns"), Recorder("calls")
    routed = RoutedLLM(turns=turns, calls=calls)
    items: list[StreamItem | str] = [
        i async for i in routed.stream(system=[], history=[], tools=[], effort="low")
    ]
    assert items == ["turns"]
    answer = await routed.structured(
        name="score", system="s", user="u", schema=BaseModel, effort="low"
    )
    assert answer.data == {"from": "calls"}
    assert turns.calls == ["stream"] and calls.calls == ["structured:score"]


def production(**overrides: str) -> Settings:
    values = {
        "environment": "production",
        "secret_key": "x" * 48,
        "app_url": "https://parley.example",
        "api_url": "https://api.parley.example",
        "neon_auth_url": "https://main.neonauth.example/neondb/auth",
        "auth_dev_issuer": "false",
        "fake_providers": "false",
        "millionverifier_api_key": "mv-key",
        "pdl_api_key": "pdl-key",
        "google_client_id": "client-id",
        "google_client_secret": "client-secret",
        "llm": "anthropic",
        "anthropic_api_key": "a-key",
        "gemini_api_key": "",
        "llm_chat": "",
        "llm_source": "",
        "llm_write": "",
        "llm_calls": "",
        "temporal_address": "parley.a1b2c.tmprl.cloud:7233",
        "temporal_api_key": "temporal-key",
        "storage_url": "r2://parley-files",
        "r2_endpoint": "https://account.r2.cloudflarestorage.com",
        "r2_access_key_id": "r2-id",
        "r2_secret_access_key": "r2-secret",
    }
    values.update(overrides)
    return Settings.model_validate(values)


def test_production_accepts_either_provider_with_its_key() -> None:
    assert production().production_errors() == []
    assert (
        production(llm="gemini", anthropic_api_key="", gemini_api_key="g").production_errors() == []
    )


def test_production_needs_the_key_of_every_provider_in_use() -> None:
    errors = production(llm_calls="gemini").production_errors()
    assert any("GEMINI_API_KEY" in e for e in errors)
    errors = production(anthropic_api_key="").production_errors()
    assert any("ANTHROPIC_API_KEY" in e for e in errors)


def test_production_refuses_the_fake() -> None:
    assert any("fake" in e for e in production(llm="fake").production_errors())
