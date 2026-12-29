"""The context Parley sees in a chat turn (`.docs/agent-runtime.md` section 3.2): its fixed
order, what the subject holds, how the conversation is rendered, and the summary fold."""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, turns
from app.activity import record
from app.agents import context
from app.agents.engine import AssistantTurn, UserText
from app.agents.fake import FakeLLM, text_turn
from app.agents.roles import PLANNER
from app.settings import get_settings
from app.shapes import Attachment, CardRef, NextStep
from app.tables import Activity, Search, Turn
from tests import outreach
from tests.conftest import MakeUser, UseLLM
from tests.helpers import count_of, send, sign_in


def turn(setup: outreach.Setup, at: datetime, speaker: str, body: str, **extra: object) -> Turn:
    return Turn(
        user_id=setup.user.id,
        search_id=setup.search.id,
        speaker=speaker,
        body=body,
        created_at=at,
        **extra,
    )


async def test_a_search_thread_is_built_in_order(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    new = await outreach.candidate(session, setup, name="Priya Raman", stage="new")
    await candidates.propose(
        session, setup.user, setup.search, new, await outreach.person_of(session, new)
    )
    base = datetime.now(UTC) - timedelta(hours=2)
    old = await record(
        session,
        user_id=setup.user.id,
        actor="you",
        verb="search.started",
        search_id=setup.search.id,
    )
    old.created_at = base
    session.add(turn(setup, base + timedelta(minutes=1), "you", "Start it"))
    session.add(turn(setup, base + timedelta(minutes=2), "parley", "Started."))
    later = await record(
        session, user_id=setup.user.id, actor="you", verb="search.paused", search_id=setup.search.id
    )
    later.created_at = base + timedelta(minutes=3)
    await session.commit()

    built = await context.build(session, setup.user, setup.search, FakeLLM())
    roles, recruiter, subject = built.system
    # 1 and 2: the role prompt, after the tools, with a breakpoint.
    assert roles.text == PLANNER.system
    assert roles.cache
    # 3: the recruiter, between the two breakpoints.
    assert not recruiter.cache
    assert recruiter.text.startswith("# The recruiter\nName: Avery Chen")
    assert '"provider": "gmail"' in recruiter.text
    assert '"status": "ok"' in recruiter.text
    # 4: the subject, with its breakpoint.
    assert subject.cache
    lines = subject.text.splitlines()
    assert lines[0] == "# This thread"
    order = ["Brief:", "Effective rules:", "Pipeline by stage:", "Next steps", "Open decisions:"]
    found = [next(i for i, ln in enumerate(lines) if ln.startswith(p)) for p in order]
    assert found == sorted(found)
    assert '"new": {"at_or_above_line": 1, "not_scored": 0, "people": 1}' in subject.text
    assert "- person Priya Raman (decision " in subject.text
    # Only what happened since Parley's last turn.
    since = subject.text.split("Since your last turn here:")[1]
    assert "Paused Senior Backend Engineer, Payments" in since
    assert "Started" not in since
    # 5: the conversation.
    assert [type(m).__name__ for m in built.history] == ["UserText", "AssistantTurn"]


async def test_next_steps_read_soonest_first_then_undated_by_name(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    soon = datetime.now(UTC) + timedelta(days=1)
    for name, at in [("Zoe Park", None), ("Maya Okafor", soon), ("Ada Lin", None)]:
        c = await outreach.candidate(session, setup, name=name, stage="contacted")
        c.next_step = NextStep(kind="wait_reply", label="Waiting for a reply", at=at)
    await session.commit()
    steps = await candidates.next_steps(session, setup.search)
    assert [s["name"] for s in steps] == ["Maya Okafor", "Ada Lin", "Zoe Park"]


async def test_today_lists_every_open_search(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user)
    session.add(
        Search(
            user_id=setup.user.id,
            title="Closed role",
            status="closed",
            closed_reason="filled",
            closed_at=datetime.now(UTC),
        )
    )
    await session.commit()
    built = await context.build(session, setup.user, None, FakeLLM())
    subject = built.system[2].text
    assert "The Today conversation" in subject
    assert f'"Senior Backend Engineer, Payments" (id {setup.search.id}): running' in subject
    assert "Closed role" not in subject


async def test_the_conversation_marks_updates_and_cards(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    base = datetime.now(UTC) - timedelta(minutes=30)
    search_id = setup.search.id
    session.add_all(
        [
            # Leading Parley messages are dropped: the history starts with a user message.
            turn(setup, base, "parley", "Welcome."),
            turn(setup, base + timedelta(minutes=1), "you", "Show me the plan"),
            turn(
                setup,
                base + timedelta(minutes=2),
                "parley",
                "Here it is.",
                cards=[CardRef(type="plan", ref=f"search:{search_id}")],
            ),
            turn(
                setup,
                base + timedelta(minutes=3),
                "parley",
                "Found 3 people overnight.",
                kind="update",
                cards=[CardRef(type="people", ref=f"search:{search_id}:proposed")],
            ),
            turn(setup, base + timedelta(minutes=4), "you", "Thanks"),
        ]
    )
    await session.commit()
    built = await context.build(session, setup.user, setup.search, FakeLLM())
    history = built.history
    assert [type(m).__name__ for m in history] == [
        "UserText",
        "AssistantTurn",
        "UserText",
        "UserText",
    ]
    assert isinstance(history[1], AssistantTurn)
    assert history[1].text == (
        "Here it is.\n\n[plan card: the plan for Senior Backend Engineer, Payments]"
    )
    update = history[2]
    assert isinstance(update, UserText)
    assert update.text.startswith("[update, ")
    assert update.text.endswith(
        "] Found 3 people overnight. "
        "[people card: proposed people in Senior Backend Engineer, Payments]"
    )


async def many_turns(setup: outreach.Setup, session: AsyncSession, n: int) -> list[Turn]:
    base = datetime.now(UTC) - timedelta(hours=1)
    rows = [
        turn(
            setup,
            base + timedelta(minutes=i),
            "you" if i % 2 == 0 else "parley",
            f"Turn {i}: " + "words " * 40,
        )
        for i in range(n)
    ]
    session.add_all(rows)
    await session.commit()
    return rows


async def test_a_long_thread_folds_into_a_summary(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "fold_tokens", 200)
    monkeypatch.setattr(get_settings(), "fold_keep", 2)
    setup = await outreach.ready(session, make_user)
    rows = await many_turns(setup, session, 10)
    llm = FakeLLM()

    built = await context.build(session, setup.user, setup.search, llm)
    await session.commit()
    assert llm.structured_calls == [("summarise", "low")]
    assert built.usage
    assert built.usage[0].total > 0
    [summary] = (await session.scalars(select(Turn).where(Turn.kind == "summary"))).all()
    # Dated at the last turn it folds, so the turns after it still follow it.
    assert summary.created_at == rows[7].created_at
    assert summary.body.startswith("8 earlier turns folded.")
    first = built.history[0]
    assert isinstance(first, UserText)
    assert first.text.startswith(context.SUMMARY_LEAD)
    assert [getattr(m, "text", "")[:7] for m in built.history[1:]] == ["Turn 8:", "Turn 9:"]

    # The next turn sends the summary and what followed it, and folds nothing more.
    again = await context.build(session, setup.user, setup.search, llm)
    assert llm.structured_calls == [("summarise", "low")]
    assert [getattr(m, "text", "")[:7] for m in again.history[1:]] == ["Turn 8:", "Turn 9:"]
    # The web app never lists the summary.
    visible = await session.scalar(select(func.count()).select_from(Turn).where(turns.visible()))
    assert visible == 10


async def test_many_short_turns_fold_instead_of_dropping_out(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "fold_keep", 4)
    setup = await outreach.ready(session, make_user)
    await many_turns(setup, session, context.THREAD_LIMIT + 10)
    llm = FakeLLM()

    built = await context.build(session, setup.user, setup.search, llm)
    await session.commit()
    assert llm.structured_calls == [("summarise", "low")]
    [summary] = (await session.scalars(select(Turn).where(Turn.kind == "summary"))).all()
    # Every turn but the newest four is in the summary, the very first one included.
    assert summary.body.startswith(f"{context.THREAD_LIMIT + 6} earlier turns folded.")
    assert len(built.history) == 1 + 4


async def test_the_summary_counts_toward_a_reply_that_runs_no_tools(
    client: AsyncClient,
    session: AsyncSession,
    make_user: MakeUser,
    use_llm: UseLLM,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "fold_tokens", 200)
    monkeypatch.setattr(get_settings(), "fold_keep", 2)
    fake = use_llm(FakeLLM([text_turn("Noted.")]))
    setup = await outreach.ready(session, make_user)
    await many_turns(setup, session, 10)
    sign_in(client, setup.user)
    await send(client, "Thanks", search_id=str(setup.search.id))
    assert fake.structured_calls == [("summarise", "low")]
    finished = await session.scalar(select(Activity).where(Activity.verb == "run.finished"))
    assert finished is not None
    # The scripted answer costs 30 tokens; the summary the thread was folded into counts too.
    tokens = finished.data["tokens"]
    assert isinstance(tokens, int)
    assert tokens > 30


async def test_earlier_files_are_named_from_the_turn_without_reading_storage(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    base = datetime.now(UTC) - timedelta(minutes=10)
    # The file was never stored (or has since been deleted): the turn still names it.
    attached = Attachment(key=f"u/{setup.user.id}/t/{'0' * 32}-jd.pdf", name="jd.pdf")
    session.add_all(
        [
            turn(setup, base, "you", "Here's the role", attachments=[attached]),
            turn(setup, base + timedelta(minutes=1), "parley", "Thanks, I've read it."),
        ]
    )
    await session.commit()
    built = await context.build(session, setup.user, setup.search, FakeLLM())
    first = built.history[0]
    assert isinstance(first, UserText)
    assert first.text == 'Here\'s the role\n\n[Attached file "jd.pdf"]'


async def test_a_chat_turn_folds_and_counts_the_summary(
    client: AsyncClient,
    session: AsyncSession,
    make_user: MakeUser,
    llm: FakeLLM,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "fold_tokens", 200)
    monkeypatch.setattr(get_settings(), "fold_keep", 2)
    setup = await outreach.ready(session, make_user)
    await many_turns(setup, session, 10)
    sign_in(client, setup.user)
    _, events = await send(client, "Hello", search_id=str(setup.search.id))
    assert events[-1].event == "done"
    assert ("summarise", "low") in llm.structured_calls
    seen = llm.seen_history[0]
    assert isinstance(seen[0], UserText)
    assert seen[0].text.startswith(context.SUMMARY_LEAD)
    finished = await session.scalar(select(Activity).where(Activity.verb == "run.finished"))
    assert finished is not None
    assert count_of(finished.data, "tokens") > 0
    page = (await client.get("/api/turns", params={"search": str(setup.search.id)})).json()
    assert len(page["turns"]) == 12
