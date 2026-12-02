"""How a chat turn runs: the thread's lock against updates, and the same code on Gemini."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from google.genai import types
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import turns
from app.agents import llm as llm_module
from app.agents.fake import FakeLLM, text_turn
from app.agents.gemini import GeminiLLM
from app.agents.llm import get_llm, llm_for
from app.agents.runtime import StreamItem
from app.db import get_sessionmaker
from app.settings import get_settings
from app.tables import Search, Turn
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import send, sign_in, text_of


class Held(FakeLLM):
    """A scripted run that holds its first turn until the test lets it go."""

    def __init__(self) -> None:
        super().__init__([text_turn("Here you go.")])
        self.started = asyncio.Event()
        self.go = asyncio.Event()

    async def stream(self, **kwargs: Any) -> AsyncIterator[StreamItem]:
        self.started.set()
        await self.go.wait()
        async for item in super().stream(**kwargs):
            yield item


async def test_an_update_waits_for_the_chat_turn_in_its_thread(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser, app: FastAPI
) -> None:
    setup = await outreach.ready(session, make_user)
    fake = Held()
    app.dependency_overrides[get_llm] = lambda: fake
    sign_in(client, setup.user)
    chatting = asyncio.create_task(send(client, "How's it going?", search_id=str(setup.search.id)))
    await asyncio.wait_for(fake.started.wait(), timeout=10)

    async def post_update() -> uuid.UUID:
        async with get_sessionmaker()() as s:
            row = await turns.write_turn(
                s,
                user_id=setup.user.id,
                search_id=setup.search.id,
                speaker="parley",
                kind="update",
                body="Found 2 people.",
                key="round:test:1",
            )
            await s.commit()
            return row.id

    posting = asyncio.create_task(post_update())
    await asyncio.sleep(0.3)
    # The chat turn holds the thread, so the update is still waiting for it.
    assert not posting.done()
    # Another thread isn't held.
    async with get_sessionmaker()() as s:
        await turns.write_turn(
            s, user_id=setup.user.id, search_id=None, speaker="parley", kind="update", body="x"
        )
        await s.commit()

    fake.go.set()
    _, events = await asyncio.wait_for(chatting, timeout=20)
    update_id = await asyncio.wait_for(posting, timeout=10)
    assert text_of(events) == "Here you go."
    rows = (
        await session.scalars(
            select(Turn).where(Turn.search_id == setup.search.id).order_by(Turn.created_at)
        )
    ).all()
    assert [(t.speaker, t.kind) for t in rows] == [
        ("you", "message"),
        ("parley", "message"),
        ("parley", "update"),
    ]
    assert rows[-1].id == update_id and rows[1].body == "Here you go."


async def test_a_second_message_waits_for_the_turn_before_it(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser, app: FastAPI
) -> None:
    setup = await outreach.ready(session, make_user)
    fake = Held()
    fake._script = [text_turn("First."), text_turn("Second.")]
    app.dependency_overrides[get_llm] = lambda: fake
    sign_in(client, setup.user)
    first = asyncio.create_task(send(client, "One", search_id=str(setup.search.id)))
    await asyncio.wait_for(fake.started.wait(), timeout=10)
    second = asyncio.create_task(send(client, "Two", search_id=str(setup.search.id)))
    await asyncio.sleep(0.3)
    assert fake.calls == 0 and not second.done()
    fake.go.set()
    _, one = await asyncio.wait_for(first, timeout=20)
    _, two = await asyncio.wait_for(second, timeout=20)
    assert (text_of(one), text_of(two)) == ("First.", "Second.")
    # The second turn saw the first one's answer.
    assert "First." in [getattr(m, "text", "") for m in fake.seen_history[1]]


# --- the same chat on Gemini -----------------------------------------------------------------


def _chunk(parts: list[types.Part], finish: bool = False) -> types.GenerateContentResponse:
    return types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                content=types.Content(role="model", parts=parts),
                finish_reason=types.FinishReason.STOP if finish else None,
            )
        ],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=900, candidates_token_count=40, total_token_count=940
        )
        if finish
        else None,
    )


async def test_chat_runs_on_gemini_when_llm_chat_says_so(
    client: AsyncClient,
    session: AsyncSession,
    make_user: MakeUser,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "llm", "anthropic")
    monkeypatch.setattr(settings, "llm_chat", "gemini")
    monkeypatch.setattr(settings, "llm_calls", "gemini")
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    gemini = GeminiLLM(api_key="test-key")
    monkeypatch.setattr(llm_module, "_gemini", lambda key, model: gemini)

    seen: list[dict[str, Any]] = []
    responses = [
        [
            _chunk([types.Part(text="Let me look. ")]),
            _chunk(
                [types.Part(function_call=types.FunctionCall(id="c1", name="show_plan", args={}))],
                finish=True,
            ),
        ],
        [_chunk([types.Part(text="Here's the plan.")], finish=True)],
    ]

    async def generate_content_stream(**kwargs: Any) -> AsyncIterator[Any]:
        seen.append(kwargs)
        entry = responses.pop(0)

        async def gen() -> AsyncIterator[Any]:
            for c in entry:
                yield c

        return gen()

    models = SimpleNamespace(generate_content_stream=generate_content_stream)
    gemini._client = SimpleNamespace(aio=SimpleNamespace(models=models))  # type: ignore[assignment]

    chosen = llm_for("chat")
    assert chosen is gemini
    app.dependency_overrides[get_llm] = lambda: chosen

    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    _, events = await send(client, "Show me the plan", search_id=str(setup.search.id))
    assert text_of(events) == "Let me look. Here's the plan."
    assert [e.data["type"] for e in events if e.event == "card"] == ["plan"]

    # The same context, in the same order, as one system instruction; the same tools.
    config = seen[0]["config"]
    instruction = config.system_instruction
    assert instruction.startswith("# Who you are")
    assert instruction.index("# The recruiter") < instruction.index("# This thread")
    declared = [f.name for t in config.tools for f in t.function_declarations]
    assert declared == sorted(declared) and "decide" in declared
    # The tool result went back as a function response named after the call.
    second = seen[1]["contents"]
    response = second[-1].parts[0].function_response
    assert response.name == "show_plan" and response.id == "c1"
    search = await session.get(Search, setup.search.id)
    assert search is not None
