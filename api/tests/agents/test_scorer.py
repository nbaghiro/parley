"""Scoring with structured output (`.docs/agents.md` section 4.4): what the model returns is checked
against the rubric, failures leave people unscored, and the daily allowance is respected."""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import scorer
from app.agents.claude import build_structured_request
from app.agents.engine import Usage
from app.agents.fake import FakeLLM, fake_score
from app.agents.profiles import ProfileDraft
from app.demo import payments_brief
from app.settings import get_settings
from app.shapes import Brief, Origin, Profile
from app.tables import Activity, Candidate, Person, Search, User
from tests.conftest import MakeUser
from tests.helpers import items, obj


def test_answers_are_lined_up_with_the_rubric() -> None:
    brief = Brief.model_validate(payments_brief())
    answer = scorer.ScoreAnswer(
        verdicts=[
            scorer.VerdictOut(line="payments OR ledger experience", result="met", evidence="Yes."),
            scorer.VerdictOut(line="Something invented", result="met", evidence="No."),
        ]
    )
    checked = scorer.checked(answer, brief)
    assert [(v.line, v.result) for v in checked] == [
        ("Payments or ledger experience", "met"),
        ("Go or Java in production", "missed"),
        ("Seniority and scope", "missed"),
        ("Location fit", "missed"),
    ]


def test_the_fake_scores_from_the_profile() -> None:
    brief = Brief.model_validate(payments_brief())
    strong = Profile(
        title="Staff Engineer, Payments",
        company="Lumen Pay",
        location="Toronto, Ontario, Canada",
        years=10,
        skills=["Go"],
    )
    weak = Profile(title="Designer", location="Denver, Colorado, United States", years=2)
    good = [obj(v) for v in items(fake_score(scorer.request_text(brief, "A", strong))["verdicts"])]
    bad = [obj(v) for v in items(fake_score(scorer.request_text(brief, "B", weak))["verdicts"])]
    assert [v["result"] for v in good] == ["met", "met", "met", "met"]
    assert [v["result"] for v in bad] == ["missed", "missed", "partial", "missed"]
    assert good[0]["evidence"] == "Staff Engineer, Payments at Lumen Pay."


def test_the_requests_are_valid_structured_output() -> None:
    for schema in (scorer.ScoreAnswer, ProfileDraft):
        request = build_structured_request(system="s", user="u", schema=schema, effort="medium")
        fmt = obj(obj(request["output_config"])["format"])
        assert fmt["type"] == "json_schema"
        assert obj(fmt["schema"])["additionalProperties"] is False


async def _people(
    session: AsyncSession, make_user: MakeUser
) -> tuple[Search, list[tuple[Candidate, Person]]]:
    user = await make_user()
    search = Search(user_id=user.id, title="S", brief=payments_brief(), status="running")
    session.add(search)
    await session.flush()
    rows = []
    for i in range(3):
        person = Person(
            user_id=user.id,
            name=f"P{i}",
            profile=Profile(title="Senior Engineer", years=7),
            origin=Origin(kind="paste", fetched_at=datetime.now(UTC)),
        )
        session.add(person)
        await session.flush()
        c = Candidate(user_id=user.id, search_id=search.id, person_id=person.id)
        session.add(c)
        rows.append((c, person))
    await session.commit()
    return search, rows


async def test_a_failed_request_leaves_people_unscored(
    session: AsyncSession, make_user: MakeUser
) -> None:
    search, rows = await _people(session, make_user)
    owner = await session.get(User, search.user_id)
    assert owner is not None
    spent: list[Usage] = []

    async def spend(task: str, usage: Usage) -> None:
        spent.append(usage)

    batch = await scorer.score_all(
        session, owner, search, rows, FakeLLM(fail_structured=True), spend=spend
    )
    assert [r.error for r in batch.results] == ["The fake model failed on purpose."] * 3
    assert all(c.verdicts == [] and c.fit is None for c, _ in rows)
    assert spent == []

    batch = await scorer.score_all(session, owner, search, rows, FakeLLM(), spend=spend)
    assert len(batch.results) == 3
    assert all(r.error is None for r in batch.results)
    assert len(spent) == 3
    assert all(c.verdicts for c, _ in rows)
    # The fit is stored with the verdicts.
    assert all(c.fit is not None for c, _ in rows)


async def test_scoring_stops_at_the_daily_allowance(
    session: AsyncSession, make_user: MakeUser
) -> None:
    search, rows = await _people(session, make_user)
    owner = await session.get(User, search.user_id)
    assert owner is not None
    session.add(
        Activity(
            user_id=owner.id,
            actor="parley",
            verb="run.finished",
            search_id=search.id,
            data={"tokens": get_settings().daily_tokens},
        )
    )
    await session.flush()

    async def spend(task: str, usage: Usage) -> None:
        raise AssertionError("nothing should be spent")

    batch = await scorer.score_all(session, owner, search, rows, FakeLLM(), spend=spend)
    assert batch.capped
    assert batch.results == []
