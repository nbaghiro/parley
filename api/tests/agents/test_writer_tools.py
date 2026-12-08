"""The Writer's tools where they spend credits or touch a message that could reach someone
(`app.agents.tools.writer`): finding and verifying an address, rewriting a draft, and answering
a reply. The checks here are the ones that keep a run on its own recruiter's candidate, reply
and draft (`.docs/testing-plan.md` section 3.3). Findymail and MillionVerifier are the
in-process fakes, steered by the address or company.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app import signals
from app.agents.fake import FakeLLM, text_turn, tool_turn
from app.agents.roles import REWRITE, WRITER, Role
from app.agents.runtime import JsonObject, RunContext, ToolResults, run_agent
from app.agents.tools import writer
from app.tables import Candidate, Message
from tests import outreach
from tests.conftest import MakeUser


async def run_tool(
    session: AsyncSession,
    setup: outreach.Setup,
    tool: str,
    args: dict[str, Any],
    *,
    role: Role = WRITER,
    candidate: Candidate | None = None,
    inputs: dict[str, Any] | None = None,
) -> tuple[RunContext, JsonObject, bool]:
    """Run `role` for one tool call. Returns the run's context (its `credits` are what the call
    charged), the result the model got back and whether it failed."""
    llm = FakeLLM([tool_turn(tool, args), text_turn("Done.")])
    ctx = RunContext(
        session=session,
        user=setup.user,
        search=setup.search,
        run_id=uuid.uuid4(),
        role=role.name,
        llm=llm,
        candidate_id=candidate.id if candidate else None,
        inputs=inputs or {},
    )
    async for _ in run_agent(ctx, system=[], history=[], tools=list(role.tools), effort="low"):
        pass
    results = llm.seen_history[1][-1]
    assert isinstance(results, ToolResults)
    return ctx, results.results[0].content, results.results[0].is_error


# --- find_email and verify_email ------------------------------------------------------------


async def test_finding_an_address_already_known_charges_nothing(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    ctx, out, failed = await run_tool(
        session, setup, "find_email", {"candidate_id": str(c.id)}, candidate=c
    )
    assert not failed and out["already_known"] and out["email"] == "maya@lumenpay.example"
    assert ctx.credits == 0 and c.person_id not in ctx.looked_up


async def test_finding_an_address_charges_one_credit(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, email=None)
    ctx, out, failed = await run_tool(
        session, setup, "find_email", {"candidate_id": str(c.id)}, candidate=c
    )
    assert not failed and out == {"found": True, "email": "maya.okafor@lumenpay.example"}
    assert ctx.credits == 1 and c.person_id in ctx.looked_up
    person = await outreach.person_of(session, c)
    await session.refresh(person)
    assert person.email == "maya.okafor@lumenpay.example"


async def test_finding_no_address_says_so(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, email=None, company="Stealth Startup")
    ctx, out, failed = await run_tool(
        session, setup, "find_email", {"candidate_id": str(c.id)}, candidate=c
    )
    assert not failed and out == {"found": False, "email": None}
    # Looked for, so an email step can fall back to LinkedIn now.
    assert c.person_id in ctx.looked_up


async def test_without_an_email_finder_nothing_is_charged(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, email=None)
    monkeypatch.setattr(writer, "email_finder", lambda: None)
    ctx, out, failed = await run_tool(
        session, setup, "find_email", {"candidate_id": str(c.id)}, candidate=c
    )
    assert failed and out["error"].startswith("Email finding isn't set up")
    assert ctx.credits == 0


async def test_verifying_an_address(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user)
    good = await outreach.candidate(session, setup, verified=None)
    ctx, out, failed = await run_tool(
        session, setup, "verify_email", {"candidate_id": str(good.id)}, candidate=good
    )
    assert not failed and out["result"] == "verified" and ctx.credits == 1

    bad = await outreach.candidate(
        session, setup, name="Nina Volkova", email="nina@invalid.example", verified=None
    )
    _, out, failed = await run_tool(
        session, setup, "verify_email", {"candidate_id": str(bad.id)}, candidate=bad
    )
    assert not failed and out["result"] == "invalid"


async def test_verifying_fails_without_an_address_or_a_verifier(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = await outreach.ready(session, make_user)
    none = await outreach.candidate(session, setup, email=None)
    ctx, out, failed = await run_tool(
        session, setup, "verify_email", {"candidate_id": str(none.id)}, candidate=none
    )
    assert failed and out["error"] == "There's no address for Maya to verify. Call find_email."
    assert ctx.credits == 0

    down = await outreach.candidate(
        session, setup, name="Sam Lee", email="sam@unverifiable.example", verified=None
    )
    _, out, failed = await run_tool(
        session, setup, "verify_email", {"candidate_id": str(down.id)}, candidate=down
    )
    assert failed and "couldn't be checked right now" in out["error"]

    monkeypatch.setattr(writer, "email_verifier", lambda: None)
    ctx, out, failed = await run_tool(
        session, setup, "verify_email", {"candidate_id": str(down.id)}, candidate=down
    )
    assert failed and out["error"].startswith("Email verification isn't set up")
    assert ctx.credits == 0


# --- rewriting a draft ----------------------------------------------------------------------


async def test_a_rewrite_replaces_the_text_of_a_failed_draft_and_tells_its_workflow(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="failed")
    args = {"candidate_id": str(c.id), "channel": "email", "subject": "", "body": "Shorter."}
    _, out, failed = await run_tool(
        session,
        setup,
        "draft_message",
        args,
        role=REWRITE,
        candidate=c,
        inputs={"rewrite": str(m.id)},
    )
    assert not failed and out == {"message_id": str(m.id), "status": "draft", "rewritten": True}
    await session.refresh(m)
    assert m.body == "Shorter." and m.author == "parley"
    assert m.subject == "Senior Backend Engineer at Northwind"
    queued = session.info.get("signals", [])
    assert (
        signals.Signal(
            "signal", signals.candidate_workflow(c.id), "edit", {"message_id": str(m.id)}
        )
        in queued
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
        setup,
        "draft_message",
        args,
        role=REWRITE,
        candidate=c,
        inputs={"rewrite": str(theirs.id)},
    )
    assert failed and out["error"] == "The draft being rewritten is for someone else."
    _, out, failed = await run_tool(
        session,
        setup,
        "draft_message",
        args,
        role=REWRITE,
        candidate=c,
        inputs={"rewrite": str(gone.id)},
    )
    assert failed and out["error"] == "That message has already gone, so it can't be rewritten."
    await session.refresh(theirs)
    assert theirs.body != "Shorter."


# --- answering a reply ----------------------------------------------------------------------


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
            mine,
            "draft_answer",
            {"reply_id": reply_id, "body": "Happy to."},
            candidate=talking,
        )
        assert failed and out["error"] == error

    declined = await outreach.candidate(session, mine, stage="declined")
    reply = await outreach.reply(session, mine, declined)
    _, out, failed = await run_tool(
        session,
        mine,
        "draft_answer",
        {"reply_id": str(reply.id), "body": "Happy to."},
        candidate=declined,
    )
    assert failed and out["error"] == "Maya Okafor is declined, so Parley doesn't answer them."
    assert (await session.get(Message, reply.id)) is not None
