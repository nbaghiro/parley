"""The decisions API: open decisions in Needs you's order, recent decisions, answering one, and
answering a batch all or none."""

import asyncio
import uuid
from collections import Counter

import pytest
from httpx import AsyncClient
from sqlalchemy import Select, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, decisions, replies, signals
from app.db import get_sessionmaker
from app.replies import Reading
from app.signals import RecordingClient
from app.tables import Activity, Candidate, Decision, Message, User
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import at_once, queued_for_rows, sign_in


async def _propose(session: AsyncSession, setup: outreach.Setup, c: Candidate) -> Decision:
    await candidates.propose(
        session, setup.user, setup.search, c, await outreach.person_of(session, c)
    )
    await session.commit()
    d = await decisions.open_one(session, user_id=setup.user.id, kind="person", candidate_id=c.id)
    assert d is not None
    return d


async def _ask_message(session: AsyncSession, setup: outreach.Setup, m: Message) -> Decision:
    d = await decisions.ask(
        session,
        user_id=setup.user.id,
        kind="message",
        workflow_id=signals.candidate_workflow(m.candidate_id),
        key=f"message:{m.key}:0",
        search_id=setup.search.id,
        candidate_id=m.candidate_id,
        message_id=m.id,
    )
    await session.commit()
    return d


async def _hand_off(session: AsyncSession, setup: outreach.Setup, c: Candidate) -> None:
    user = await session.get(User, setup.user.id)
    assert user is not None
    r = await outreach.reply(session, setup, c, body="Keen to talk!")
    t = await replies.owned_reply(session, user, r.id)
    assert t is not None
    await replies.apply_reading(session, user, t, Reading("interested", "Keen to talk.", None))
    await session.commit()


async def test_open_decisions_come_hand_offs_first(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="new")
    await _propose(session, setup, maya)
    dan = await outreach.candidate(session, setup, name="Dan Ray")
    await _ask_message(session, setup, await outreach.message(session, setup, dan))
    elena = await outreach.candidate(session, setup, name="Elena Petrova", stage="replied")
    await _hand_off(session, setup, elena)

    page = (await client.get("/api/decisions")).json()
    kinds = [d["kind"] for d in page["decisions"]]
    assert kinds == ["handoff", "message", "person"]
    handoff, message, person = page["decisions"]
    assert handoff["text"] == "Elena Petrova is ready for you: Keen to talk."
    assert handoff["answers"] == ["handled"]
    assert handoff["card_key"] == f"person:candidate:{elena.id}"
    assert message["text"] == "Approve the message to Dan Ray"
    assert message["answers"] == ["approve", "discard"]
    assert person["person_name"] == "Maya Okafor"
    assert person["answers"] == ["approve", "skip"]
    assert person["search_title"] == "Senior Backend Engineer, Payments"

    only = (await client.get("/api/decisions", params={"kind": "person"})).json()
    assert [d["kind"] for d in only["decisions"]] == ["person"]
    narrowed = await client.get("/api/decisions", params={"search": str(setup.search.id)})
    assert len(narrowed.json()["decisions"]) == 3
    bad = await client.get("/api/decisions", params={"before": str(uuid.uuid4())})
    assert bad.status_code == 422

    one = (await client.get(f"/api/decisions/{person['id']}")).json()
    assert one["card"]["type"] == "person"
    assert one["card"]["candidate_id"] == str(maya.id)


async def test_open_decisions_page_on_past_the_first_page(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    for name in ("Maya Okafor", "Priya Raman"):
        c = await outreach.candidate(session, setup, name=name, stage="new")
        await _propose(session, setup, c)
    dan = await outreach.candidate(session, setup, name="Dan Ray")
    await _ask_message(session, setup, await outreach.message(session, setup, dan))
    whole = (await client.get("/api/decisions")).json()
    assert whole["before"] is None

    seen: list[str] = []
    params: dict[str, str | int] = {"limit": 1}
    while True:
        page = (await client.get("/api/decisions", params=params)).json()
        seen += [d["id"] for d in page["decisions"]]
        if page["before"] is None:
            break
        params["before"] = page["before"]
    assert seen == [d["id"] for d in whole["decisions"]]
    assert [d["person_name"] for d in whole["decisions"]] == [
        "Dan Ray",
        "Priya Raman",
        "Maya Okafor",
    ]


async def test_answering_one_runs_the_cards_action_and_signals_after_commit(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="new")
    d = await _propose(session, setup, maya)

    wrong = await client.post(f"/api/decisions/{d.id}/resolve", json={"answer": "send"})
    assert wrong.status_code == 409
    assert wrong.json()["detail"]["message"] == "A person decision takes approve or skip."

    r = await client.post(f"/api/decisions/{d.id}/resolve", json={"answer": "approve"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "resolved"
    assert body["answer"] == {"approve": True}
    assert body["text"] == "Approved Maya Okafor"
    assert body["answers"] == []
    assert body["card"]["stage"] == "approved"
    assert [s.workflow_id for s in sent.named("CandidateWorkflow")] == [
        signals.candidate_workflow(maya.id)
    ]

    again = await client.post(f"/api/decisions/{d.id}/resolve", json={"answer": "approve"})
    assert again.status_code == 409
    assert again.json()["detail"]["message"] == "This has already been answered."


async def test_answering_a_message_and_a_hand_off(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    dan = await outreach.candidate(session, setup, name="Dan Ray")
    m = await outreach.message(session, setup, dan)
    d = await _ask_message(session, setup, m)
    r = await client.post(f"/api/decisions/{d.id}/resolve", json={"answer": "discard", "args": {}})
    assert r.status_code == 200, r.text
    assert r.json()["card"]["status"] == "cancelled"
    assert r.json()["text"] == "Discarded the message to Dan Ray"
    decided = sent.named("decided")
    assert decided
    assert decided[-1].args == {"decision_id": str(d.id)}

    elena = await outreach.candidate(session, setup, name="Elena Petrova", stage="replied")
    await _hand_off(session, setup, elena)
    [handoff] = (await client.get("/api/decisions", params={"kind": "handoff"})).json()["decisions"]
    r = await client.post(f"/api/decisions/{handoff['id']}/resolve", json={"answer": "handled"})
    assert r.status_code == 200, r.text
    assert r.json()["card"]["stage"] == "handed_off"


async def test_recent_decisions_newest_first_a_page_at_a_time(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    ids = []
    for name in ("Maya Okafor", "Dan Ray", "Leah Park"):
        c = await outreach.candidate(session, setup, name=name, stage="new")
        ids.append((await _propose(session, setup, c)).id)
    for i, answer in zip(ids, ("approve", "skip", "approve"), strict=True):
        r = await client.post(f"/api/decisions/{i}/resolve", json={"answer": answer})
        assert r.status_code == 200, r.text

    first = (await client.get("/api/decisions", params={"status": "resolved", "limit": 2})).json()
    assert [d["text"] for d in first["decisions"]] == ["Approved Leah Park", "Skipped Dan Ray"]
    assert first["before"] == first["decisions"][-1]["id"]
    rest = (
        await client.get("/api/decisions", params={"status": "resolved", "before": first["before"]})
    ).json()
    assert [d["text"] for d in rest["decisions"]] == ["Approved Maya Okafor"]
    assert rest["before"] is None
    assert (await client.get("/api/decisions")).json()["decisions"] == []


async def test_a_batch_is_all_or_none(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    people = [
        await outreach.candidate(session, setup, name=name, stage="new")
        for name in ("Maya Okafor", "Dan Ray", "Leah Park")
    ]
    asked = [await _propose(session, setup, c) for c in people]
    dan = await outreach.candidate(session, setup, name="Sam Lee")
    message_d = await _ask_message(session, setup, await outreach.message(session, setup, dan))

    mixed = [str(asked[0].id), str(message_d.id)]
    r = await client.post("/api/decisions/resolve", json={"decision_ids": mixed, "answer": "skip"})
    assert r.status_code == 409
    assert r.json()["detail"]["message"] == (
        "Sam Lee: A message decision takes approve or discard. Nothing was changed."
    )
    assert (
        len((await client.get("/api/decisions", params={"kind": "person"})).json()["decisions"])
        == 3
    )
    assert sent.sent == []

    ids = [str(d.id) for d in asked[:2]]
    r = await client.post("/api/decisions/resolve", json={"decision_ids": ids, "answer": "approve"})
    assert r.status_code == 200, r.text
    assert r.json()["resolved"] == 2
    assert [d["text"] for d in r.json()["decisions"]] == [
        "Approved Maya Okafor",
        "Approved Dan Ray",
    ]
    assert len(sent.named("CandidateWorkflow")) == 2
    gone = await client.post(
        "/api/decisions/resolve",
        json={"decision_ids": ["0193f0e4-0000-7000-8000-000000000000"], "answer": "approve"},
    )
    assert gone.status_code == 404


async def _verbs(session: AsyncSession, candidate_id: uuid.UUID) -> Counter[str]:
    rows = await session.scalars(select(Activity.verb).where(Activity.candidate_id == candidate_id))
    return Counter(rows.all())


def _hold(*decisions_: Decision) -> Select[uuid.UUID]:
    ids = sorted(d.id for d in decisions_)
    return select(Decision.id).where(Decision.id.in_(ids)).order_by(Decision.id).with_for_update()


@pytest.mark.parametrize("first", ["approve", "skip"])
async def test_two_tabs_answering_one_person_differently_apply_only_the_first(
    client: AsyncClient,
    make_user: MakeUser,
    session: AsyncSession,
    sent: RecordingClient,
    first: str,
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="new")
    d = await _propose(session, setup, maya)
    second = "skip" if first == "approve" else "approve"

    rs = await at_once(
        _hold(d),
        client.post(f"/api/decisions/{d.id}/resolve", json={"answer": first}),
        client.post(f"/api/decisions/{d.id}/resolve", json={"answer": second}),
    )

    assert [r.status_code for r in rs] == [200, 409], [r.text for r in rs]
    assert rs[1].json()["detail"]["message"] == "This has already been answered."
    await session.refresh(maya)
    await session.refresh(d)
    assert maya.stage == ("approved" if first == "approve" else "skipped")
    assert d.answer == {"approve": first == "approve"}
    verbs = await _verbs(session, maya.id)
    assert (verbs["candidate.approved"], verbs["candidate.skipped"]) == (
        (1, 0) if first == "approve" else (0, 1)
    )
    assert len(sent.named("CandidateWorkflow")) == (1 if first == "approve" else 0)


async def test_two_tabs_approving_one_person_at_once_approve_them_once(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="new")
    d = await _propose(session, setup, maya)
    shortlist = f"people:search:{setup.search.id}:proposed"
    approve = {"verb": "approve", "ref": shortlist, "args": {"candidate_ids": [str(maya.id)]}}

    rs = await at_once(
        _hold(d),
        client.post("/api/act", json=approve),
        client.post("/api/act", json=approve),
        client.post("/api/act", json={"verb": "approve", "ref": f"person:candidate:{maya.id}"}),
        client.post(f"/api/decisions/{d.id}/resolve", json={"answer": "approve"}),
    )

    # The cards' Approve is idempotent; the decision, once answered, can't be answered again.
    assert [r.status_code for r in rs] == [200, 200, 200, 409], [r.text for r in rs]
    assert (await _verbs(session, maya.id))["candidate.approved"] == 1
    assert len(sent.named("CandidateWorkflow")) == 1
    await session.refresh(d)
    assert (d.status, d.answer) == ("resolved", {"approve": True})


@pytest.mark.parametrize("first", ["approve", "discard"])
async def test_two_tabs_answering_one_message_differently_apply_only_the_first(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, first: str
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    dan = await outreach.candidate(session, setup, name="Dan Ray")
    m = await outreach.message(session, setup, dan)
    d = await _ask_message(session, setup, m)
    second = "discard" if first == "approve" else "approve"

    rs = await at_once(
        select(Message.id).where(Message.id == m.id).with_for_update(),
        client.post(f"/api/decisions/{d.id}/resolve", json={"answer": first}),
        client.post(f"/api/decisions/{d.id}/resolve", json={"answer": second}),
    )

    assert [r.status_code for r in rs] == [200, 409], [r.text for r in rs]
    await session.refresh(m)
    await session.refresh(d)
    assert (m.status, d.answer) == (
        ("approved", {"approve": True}) if first == "approve" else ("cancelled", {"approve": False})
    )
    verbs = await _verbs(session, dan.id)
    assert verbs["message.approved"] + verbs["message.discarded"] == 1


async def test_two_batches_over_the_same_people_in_opposite_orders_take_turns(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    people = [
        await outreach.candidate(session, setup, name=name, stage="new")
        for name in ("Maya Okafor", "Dan Ray", "Leah Park")
    ]
    asked = [await _propose(session, setup, c) for c in people]
    ids = [str(d.id) for d in asked]

    rs = await at_once(
        _hold(*asked),
        client.post("/api/decisions/resolve", json={"decision_ids": ids, "answer": "approve"}),
        client.post(
            "/api/decisions/resolve", json={"decision_ids": ids[::-1], "answer": "approve"}
        ),
    )

    assert sorted(r.status_code for r in rs) == [200, 409], [r.text for r in rs]
    refused = next(r for r in rs if r.status_code == 409)
    assert refused.json()["detail"]["message"].endswith(
        "This has already been answered. Nothing was changed."
    )
    for c in people:
        assert (await _verbs(session, c.id))["candidate.approved"] == 1
    assert len(sent.named("CandidateWorkflow")) == 3


async def test_a_deadlock_answers_409_try_again_and_changes_nothing(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="new")
    d = await _propose(session, setup, maya)

    # The test takes the decision, the batch takes Maya's row and queues for the decision, then
    # the test asks for Maya's row: Postgres finds the cycle in the batch, which waited first.
    async with get_sessionmaker()() as other:
        await other.execute(text("set deadlock_timeout = '5s'"))
        await other.execute(_hold(d))
        batch = asyncio.ensure_future(
            client.post(
                "/api/decisions/resolve", json={"decision_ids": [str(d.id)], "answer": "approve"}
            )
        )
        await queued_for_rows(1)
        await other.execute(select(Candidate.id).where(Candidate.id == maya.id).with_for_update())
        await other.rollback()
        r = await batch

    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "try_again"
    await session.refresh(d)
    assert d.status == "open"
    assert (await _verbs(session, maya.id))["candidate.approved"] == 0
    assert sent.sent == []
