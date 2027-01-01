"""The Writer's tools where they spend credits or touch a message that could reach someone
(`app.agents.tools.writer`): finding and verifying an address, rewriting a draft, and answering
a reply. The checks here are the ones that keep a run on its own recruiter's candidate, reply
and draft (`.docs/testing-plan.md` section 3.3). Findymail and MillionVerifier are the
in-process fakes, steered by the address or company.
"""

import uuid
from datetime import UTC, datetime

import pytest
from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import addresses, cards, decisions, searches, signals
from app.activities.candidate import needs_guard
from app.agents.roles import REWRITE, WRITER
from app.agents.runtime import RunInputs
from app.cards.draft import DraftCard
from app.db import get_sessionmaker
from app.settings import get_settings
from app.tables import Candidate, Decision, Json, Message, Search, User
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import run_tool, string
from tests.integration.test_outreach import draft


async def test_finding_an_address_already_known_charges_nothing(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "find_email",
        {"candidate_id": str(c.id)},
        role=WRITER,
        candidate=c,
    )
    assert not failed
    assert out["already_known"]
    assert out["email"] == "maya@lumenpay.example"
    assert ctx.credits == 0
    assert c.person_id not in ctx.looked_up


async def test_finding_an_address_charges_one_credit(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, email=None)
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "find_email",
        {"candidate_id": str(c.id)},
        role=WRITER,
        candidate=c,
    )
    assert not failed
    assert out == {"found": True, "email": "maya.okafor@lumenpay.example"}
    assert ctx.credits == 1
    assert c.person_id in ctx.looked_up
    person = await outreach.person_of(session, c)
    await session.refresh(person)
    assert [(r.email, r.source) for r in person.emails] == [
        ("maya.okafor@lumenpay.example", "findymail")
    ]


async def test_finding_no_address_says_so(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, email=None, company="Stealth Startup")
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "find_email",
        {"candidate_id": str(c.id)},
        role=WRITER,
        candidate=c,
    )
    assert not failed
    assert out == {"found": False, "email": None}
    # Looked for, so an email step can fall back to LinkedIn now.
    assert c.person_id in ctx.looked_up
    # Findymail charges only for an address it finds.
    assert ctx.credits == 0


async def test_a_failed_lookup_charges_nothing(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, email=None, company="Unreachable Labs")
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "find_email",
        {"candidate_id": str(c.id)},
        role=WRITER,
        candidate=c,
    )
    assert failed
    assert "Try again later" in string(out["error"])
    assert ctx.credits == 0


async def test_without_an_email_finder_nothing_is_charged(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, email=None)
    settings = get_settings()
    monkeypatch.setattr(settings, "fake_providers", settings.fake_providers - {"findymail"})
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "find_email",
        {"candidate_id": str(c.id)},
        role=WRITER,
        candidate=c,
    )
    assert failed
    assert string(out["error"]).startswith("Email finding isn't set up")
    assert ctx.credits == 0


async def test_verifying_an_address(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user)
    good = await outreach.candidate(session, setup, verified=None)
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "verify_email",
        {"candidate_id": str(good.id)},
        role=WRITER,
        candidate=good,
    )
    assert not failed
    assert out["result"] == "verified"
    assert ctx.credits == 1

    bad = await outreach.candidate(
        session, setup, name="Nina Volkova", email="nina@invalid.example", verified=None
    )
    _, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "verify_email",
        {"candidate_id": str(bad.id)},
        role=WRITER,
        candidate=bad,
    )
    assert not failed
    assert out["result"] == "invalid"


async def test_a_failed_verification_charges_nothing(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(
        session, setup, email="someone-unverifiable@lumenpay.example", verified=None
    )
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "verify_email",
        {"candidate_id": str(c.id)},
        role=WRITER,
        candidate=c,
    )
    assert failed
    assert "couldn't be checked" in string(out["error"])
    assert ctx.credits == 0


async def test_verifying_fails_without_an_address_or_a_verifier(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = await outreach.ready(session, make_user)
    none = await outreach.candidate(session, setup, email=None)
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "verify_email",
        {"candidate_id": str(none.id)},
        role=WRITER,
        candidate=none,
    )
    assert failed
    assert out["error"] == "There's no address for Maya to verify. Call find_email."
    assert ctx.credits == 0

    down = await outreach.candidate(
        session, setup, name="Sam Lee", email="sam@unverifiable.example", verified=None
    )
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "verify_email",
        {"candidate_id": str(down.id)},
        role=WRITER,
        candidate=down,
    )
    assert failed
    assert "couldn't be checked right now" in string(out["error"])
    assert ctx.credits == 0

    settings = get_settings()
    monkeypatch.setattr(settings, "fake_providers", settings.fake_providers - {"millionverifier"})
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "verify_email",
        {"candidate_id": str(down.id)},
        role=WRITER,
        candidate=down,
    )
    assert failed
    assert string(out["error"]).startswith("Email verification isn't set up")
    assert ctx.credits == 0


async def test_a_rewrite_replaces_the_text_of_a_failed_draft_and_tells_its_workflow(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="failed")
    args = {"candidate_id": str(c.id), "channel": "email", "subject": "", "body": "Shorter."}
    _, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "draft_message",
        args,
        role=REWRITE,
        candidate=c,
        inputs=RunInputs(rewrite=m.id),
    )
    assert not failed
    assert out == {"message_id": str(m.id), "status": "draft", "rewritten": True}
    await session.refresh(m)
    assert m.body == "Shorter."
    assert m.author == "parley"
    assert m.subject == "Senior Backend Engineer at Northwind"
    queued = session.info.get("signals", [])
    assert (
        signals.Signal(
            "signal", signals.candidate_workflow(c.id), "edit", {"message_id": str(m.id)}
        )
        in queued
    )


async def _rewrite(setup: outreach.Setup, session: AsyncSession, c: Candidate, m: Message) -> Json:
    args = {"candidate_id": str(c.id), "channel": "email", "subject": "", "body": "New text."}
    _, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "draft_message",
        args,
        role=REWRITE,
        candidate=c,
        inputs=RunInputs(rewrite=m.id),
    )
    assert not failed, out
    await session.commit()
    await session.refresh(m)
    return out


async def test_rewriting_a_message_you_approved_puts_it_back_for_your_approval(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    m = await draft(session, setup, c)
    await cards.act(session, setup.user, "approve", f"draft:message:{m.id}", {})
    await session.commit()
    await session.refresh(m)
    assert m.status == "approved"

    out = await _rewrite(setup, session, c, m)
    assert out["status"] == "draft"
    rewritten = await session.get(Message, m.id)
    assert rewritten is not None
    assert rewritten.status == "draft"
    assert rewritten.body == "New text."
    asked = await decisions.open_one(
        session, user_id=setup.user.id, kind="message", message_id=m.id
    )
    assert asked is not None
    await session.refresh(c)
    assert c.next_step is not None
    assert c.next_step.kind == "wait_you"
    assert c.next_step.decision_id == str(asked.id)
    assert signals.Signal(
        "signal", signals.candidate_workflow(c.id), "edit", {"message_id": str(m.id)}
    ) in session.info.get("signals", [])
    card = await cards.load(session, setup.user, f"draft:message:{m.id}")
    assert isinstance(card, DraftCard)
    assert card.status == "draft"
    assert card.decision_id == str(asked.id)
    assert card.can_approve


async def test_rewriting_an_approved_follow_up_leaves_it_for_the_guard(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="intros")
    c = await outreach.candidate(session, setup, stage="contacted")
    await outreach.message(
        session, setup, c, status="sent", sent_at=datetime.now(UTC), thread_id="t"
    )
    m = await draft(session, setup, c)
    assert m.status == "approved"

    await _rewrite(setup, session, c, m)
    assert m.status == "approved"
    assert m.body == "New text."
    # Nobody approved this text, so the Guard reads it before it goes.
    assert await needs_guard(session, m)
    assert (
        await decisions.open_one(session, user_id=setup.user.id, kind="message", message_id=m.id)
        is None
    )


async def test_a_rewrite_is_refused_for_another_candidates_draft_or_one_already_sent(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    other = await outreach.candidate(session, setup, name="Dan Ray")
    theirs = await outreach.message(session, setup, other, status="draft")
    gone = await outreach.message(session, setup, c, status="sent", sent_at=datetime.now(UTC))
    args = {"candidate_id": str(c.id), "channel": "email", "subject": "", "body": "Shorter."}

    _, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "draft_message",
        args,
        role=REWRITE,
        candidate=c,
        inputs=RunInputs(rewrite=theirs.id),
    )
    assert failed
    assert out["error"] == "The draft being rewritten is for someone else."
    _, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "draft_message",
        args,
        role=REWRITE,
        candidate=c,
        inputs=RunInputs(rewrite=gone.id),
    )
    assert failed
    assert out["error"] == "That message has already gone, so it can't be rewritten."
    await session.refresh(theirs)
    assert theirs.body != "Shorter."


async def test_answering_needs_a_reply_in_this_search_from_someone_still_talking(
    session: AsyncSession, make_user: MakeUser
) -> None:
    mine = await outreach.ready(session, make_user, email="avery@example.com")
    theirs = await outreach.ready(session, make_user, email="blake@example.com")
    their_candidate = await outreach.candidate(session, theirs, stage="replied")
    their_reply = await outreach.reply(session, theirs, their_candidate)
    talking = await outreach.candidate(session, mine, name="Dan Ray", stage="replied")

    for reply_id, error in (
        ("nope", "nope isn't a reply id."),
        # The runtime refuses another recruiter's id before the tool sees it.
        (str(their_reply.id), f"There's no reply {their_reply.id}."),
    ):
        _, out, failed = await run_tool(
            session,
            mine.user,
            mine.search,
            "draft_answer",
            {"reply_id": reply_id, "body": "Happy to."},
            role=WRITER,
            candidate=talking,
        )
        assert failed
        assert out["error"] == error

    declined = await outreach.candidate(session, mine, stage="declined")
    reply = await outreach.reply(session, mine, declined)
    _, out, failed = await run_tool(
        session,
        mine.user,
        mine.search,
        "draft_answer",
        {"reply_id": str(reply.id), "body": "Happy to."},
        role=WRITER,
        candidate=declined,
    )
    assert failed
    assert out["error"] == "Maya Okafor is declined, so Parley doesn't answer them."
    assert (await session.get(Message, reply.id)) is not None


async def test_a_run_about_one_candidate_cant_answer_another_candidates_reply(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    x = await outreach.candidate(session, setup, stage="replied")
    y = await outreach.candidate(session, setup, name="Dan Ray", stage="replied")
    y_reply = await outreach.reply(session, setup, y)
    _, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "draft_answer",
        {"reply_id": str(y_reply.id), "body": "On-call is one week in six."},
        role=WRITER,
        candidate=y,
    )
    assert not failed
    answer_id = out["answer_id"]

    for reply_id in (str(y_reply.id), f"  {str(y_reply.id).upper()} "):
        calls: list[tuple[str, dict[str, JsonValue]]] = [
            ("draft_answer", {"reply_id": reply_id, "body": "No on-call.", "confident": True}),
            ("classify_reply", {"reply_id": reply_id}),
        ]
        for tool, args in calls:
            ctx, out, failed = await run_tool(
                session, setup.user, setup.search, tool, args, role=WRITER, candidate=x
            )
            assert failed
            assert (
                out["error"] == "That reply is about another candidate, and this run is about one."
            )
            assert not ctx.inputs.confident
    answer = await session.get(Message, answer_id)
    assert answer is not None
    assert answer.body.startswith("On-call is one week in six.")


async def test_a_padded_id_is_checked_and_used_in_its_canonical_form(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="replied")
    reply = await outreach.reply(session, setup, c)
    _, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "draft_answer",
        {"reply_id": f" {str(reply.id).upper()}\n", "body": "Happy to."},
        role=WRITER,
        candidate=c,
    )
    assert not failed, out
    assert await session.get(Message, out["answer_id"]) is not None


async def test_a_run_about_one_candidate_spends_no_credit_on_another(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    x = await outreach.candidate(session, setup)
    y = await outreach.candidate(
        session, setup, name="Dan Ray", email="dan@lumenpay.example", verified=None
    )
    for tool in ("find_email", "verify_email"):
        ctx, out, failed = await run_tool(
            session,
            setup.user,
            setup.search,
            tool,
            {"candidate_id": str(y.id)},
            role=WRITER,
            candidate=x,
        )
        assert failed
        assert out["error"] == "This run is about another candidate."
        assert ctx.credits == 0
        assert y.person_id not in ctx.looked_up


async def _meanwhile(setup: outreach.Setup, **changes: object) -> None:
    """The recruiter changes their account rules in another request while the run is going."""
    async with get_sessionmaker()() as other:
        user = await other.get(User, setup.user.id)
        assert user is not None
        user.rules = user.rules.model_copy(update=changes)
        await other.commit()


async def test_a_run_gates_with_the_autonomy_as_it_is_now(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    maya = await outreach.candidate(session, setup)
    dan = await outreach.candidate(session, setup, name="Dan Ray", email="dan@lumenpay.example")
    await _meanwhile(setup, autonomy="everything")
    args = {"candidate_id": str(maya.id), "channel": "email", "subject": "Hi", "body": "Hello."}
    _, out, failed = await run_tool(
        session, setup.user, setup.search, "draft_message", args, role=WRITER, candidate=maya
    )
    assert not failed, out
    assert out["status"] == "draft"
    assert setup.user.rules.autonomy == "everything"
    # The step commits, as a run's steps do, before the recruiter's next change.
    await session.commit()

    await _meanwhile(setup, autonomy="autopilot")
    async with get_sessionmaker()() as other:
        search = await other.get(Search, setup.search.id)
        assert search is not None
        await searches.set_rules(other, search, {"autonomy": "everything"}, actor="you")
        await other.commit()
    args = {"candidate_id": str(dan.id), "channel": "email", "subject": "Hi", "body": "Hello."}
    _, out, failed = await run_tool(
        session, setup.user, setup.search, "draft_message", args, role=WRITER, candidate=dan
    )
    assert not failed, out
    assert out["status"] == "draft"
    assert await decisions.open_one(
        session,
        user_id=setup.user.id,
        kind="message",
        message_id=uuid.UUID(string(out["message_id"])),
    )


async def test_a_run_drafts_nothing_once_its_search_closes(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    async with get_sessionmaker()() as other:
        search = await other.get(Search, setup.search.id)
        assert search is not None
        await searches.close(other, search, "filled", actor="you")
        await other.commit()
    args = {"candidate_id": str(c.id), "channel": "email", "subject": "Hi", "body": "Hello."}
    _, out, failed = await run_tool(
        session, setup.user, setup.search, "draft_message", args, role=WRITER, candidate=c
    )
    assert failed
    assert string(out["error"]).startswith("The search isn't running")
    assert await session.scalar(select(Message.id).where(Message.candidate_id == c.id)) is None
    assert (
        await session.scalar(
            select(Decision.id).where(Decision.candidate_id == c.id, Decision.status == "open")
        )
        is None
    )


async def test_a_spend_tool_sees_an_allowance_lowered_during_the_run(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, email=None)
    await _meanwhile(setup, credits=0)
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "find_email",
        {"candidate_id": str(c.id)},
        role=WRITER,
        candidate=c,
    )
    assert failed
    assert "used its provider credit allowance" in string(out["error"])
    assert ctx.credits == 0
    assert c.person_id not in ctx.looked_up


async def test_rewriting_an_answer_the_rules_no_longer_send_alone_puts_it_back(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="intros")
    c = await outreach.candidate(session, setup, stage="contacted")
    await outreach.message(
        session, setup, c, status="sent", sent_at=datetime.now(UTC), thread_id="t"
    )
    got = await outreach.reply(session, setup, c, intent="question")
    answer = await outreach.message(session, setup, c, status="approved", key=f"answer:{got.id}")
    # The rules changed under the answer, before anything looked at it again.
    await _meanwhile(setup, answers=["not_now"])

    await _rewrite(setup, session, c, answer)
    assert answer.status == "draft"
    assert await decisions.open_one(
        session, user_id=setup.user.id, kind="message", message_id=answer.id
    )


async def test_verifying_stops_when_the_search_runs_out_of_credits(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, email="maya@catchall.example", verified=None)
    person = await outreach.person_of(session, c)
    await addresses.add(session, person, "maya.okafor@lumenpay.example", source="pdl")
    search = await session.get(Search, setup.search.id)
    assert search is not None
    search.rules = search.rules.model_copy(update={"credits": 1})
    await session.commit()
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "verify_email",
        {"candidate_id": str(c.id)},
        role=WRITER,
        candidate=c,
    )
    assert not failed
    assert ctx.credits == 1
    assert out["not_checked"] == 1
    assert len(ctx.inputs.proposals) == 1
