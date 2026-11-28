"""The Sourcer and the imports (plan sections 7.3, 8 and 12): scripted FakeLLM runs per trigger,
asserting the candidates, verdicts, log rows and cards they produce, and that nothing is sent.

Triggers: a recruiter adding people in chat (pasted profile, profile URLs, a profile PDF, a CSV),
"find more people", and the source job on a live search (with and without a people search
connected, with people waiting to be scored, with a refused key, and past the daily allowance).
"""

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import crypto, worker
from app.agents.fake import FakeLLM, text_turn, tool_turn
from app.agents.runtime import JsonObject, LLMError, ToolResults
from app.agents.source import next_morning, source
from app.demo import _payments_brief
from app.settings import get_settings
from app.shapes import Origin, Profile, dump
from app.tables import Candidate, Connection, Log, Message, Search, User
from tests.conftest import MakeUser, UseLLM
from tests.helpers import pdf_bytes, send, sign_in, text_of

SAMPLES = Path(__file__).parents[1] / "fixtures" / "imports"


async def live_search(session: AsyncSession, user: User, status: str = "live") -> Search:
    search = Search(
        user_id=user.id,
        title="Senior Backend Engineer, Payments",
        brief=_payments_brief(),
        status=status,
        next_source_at=datetime.now(UTC) + timedelta(hours=8) if status == "live" else None,
    )
    session.add(search)
    await session.commit()
    return search


async def connect(session: AsyncSession, user: User, key: str = "pdl-good-key-1234") -> Connection:
    row = Connection(
        user_id=user.id, provider="pdl", handle="Key ending 1234", secret=crypto.seal(key)
    )
    session.add(row)
    await session.commit()
    return row


async def candidates_of(session: AsyncSession, search: Search) -> list[Candidate]:
    rows = await session.scalars(
        select(Candidate)
        .where(Candidate.search_id == search.id)
        .order_by(Candidate.created_at)
        .execution_options(populate_existing=True)
    )
    return list(rows.all())


async def verbs(session: AsyncSession, verb: str) -> list[Log]:
    query = select(Log).where(Log.verb == verb).order_by(Log.created_at, Log.id)
    return list((await session.scalars(query)).all())


async def nothing_was_sent(session: AsyncSession) -> None:
    sent = await session.scalar(
        select(func.count()).select_from(Message).where(Message.status.is_not(None))
    )
    assert sent == 0


# --- adding people in chat -------------------------------------------------------------------


async def test_a_pasted_profile_is_added_scored_and_shown(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await live_search(session, user)

    r, events = await send(
        client, (SAMPLES / "profile-paste.txt").read_text(), search_id=str(search.id)
    )
    assert r.status_code == 200
    cards = [e.data for e in events if e.event == "card"]
    assert cards == [
        {
            "type": "people",
            "ref": f"search:{search.id}:new",
            "key": f"people:search:{search.id}:new",
        }
    ]
    assert "error" not in [e.event for e in events]
    statuses = [e.data["text"] for e in events if e.event == "status"]
    assert statuses == ["Adding 1 person", "Scoring 1 person"]
    text = text_of(events)
    assert text.startswith("I added 1 person.")
    assert "personal one" in text

    [daniel] = await candidates_of(session, search)
    assert daniel.name == "Daniel Reyes" and daniel.stage == "new"
    assert (
        daniel.email is None and daniel.linkedin == "https://www.linkedin.com/in/daniel-reyes-dev"
    )
    assert daniel.origin["kind"] == "paste" and daniel.origin["basis"] == "legitimate_interest"
    assert [v["line"] for v in daniel.verdicts] == [
        "Payments or ledger experience",
        "Go or Java in production",
        "Seniority and scope",
        "Location fit",
    ]
    assert ("score", "medium") in llm.structured_calls
    [imported] = await verbs(session, "candidates.imported")
    assert imported.data["added"] == 1 and imported.data["dropped_personal_emails"] == 1
    [scored] = await verbs(session, "candidate.scored")
    assert scored.subject == f"candidate:{daniel.id}" and isinstance(scored.data["fit"], int)
    spent = [r for r in await verbs(session, "run.structured") if r.data["task"] == "score"]
    assert len(spent) == 1 and spent[0].data["tokens"] > 0

    # Pasting the same profile again adds nobody.
    r, events = await send(
        client, (SAMPLES / "profile-paste.txt").read_text(), search_id=str(search.id)
    )
    assert "already in this search" in text_of(events)
    assert len(await candidates_of(session, search)) == 1
    await nothing_was_sent(session)


async def test_a_csv_export_is_imported_with_its_problems_reported(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await live_search(session, user)
    upload = await client.post(
        "/api/files",
        files={
            "file": ("Payments Q4.csv", (SAMPLES / "recruiter-export.csv").read_bytes(), "text/csv")
        },
    )
    assert upload.status_code == 201, upload.text
    assert upload.json()["content_type"] == "text/csv"
    key = upload.json()["key"]

    r, events = await send(
        client, "From my Recruiter project", search_id=str(search.id), files=[key]
    )
    assert r.status_code == 200
    [card] = [e.data for e in events if e.event == "card"]
    assert card["type"] == "people"
    text = text_of(events)
    assert text.startswith("I added 3 people.")
    assert "Row 7 has no name" in text

    found = await candidates_of(session, search)
    assert sorted(c.name for c in found) == ["Hannah Lee", "Priya Natarajan", "Tomás Alvarez"]
    assert all(c.origin["kind"] == "export" and c.verdicts for c in found)
    # The Planner saw a preview of the CSV, not the whole file.
    seen = str(llm.seen_history[0][-1])
    assert "a CSV export, about" in seen


async def test_a_profile_pdf_is_imported(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await live_search(session, user, status="draft")
    lines = (SAMPLES / "linkedin-pdf.txt").read_text().splitlines()
    upload = await client.post(
        "/api/files",
        files={"file": ("Profile.pdf", pdf_bytes([lines[:30], lines[30:]]), "application/pdf")},
    )
    await send(client, "", search_id=str(search.id), files=[upload.json()["key"]])
    [maya] = await candidates_of(session, search)
    assert maya.name == "Maya Okafor" and maya.origin["kind"] == "pdf"
    assert maya.email == "maya.okafor@lumenpay.com"
    assert maya.verdicts and maya.verdicts[0]["result"] == "met"
    # The parser read it, so the model wasn't asked to.
    assert ("profile", "low") not in llm.structured_calls


async def test_profile_urls_are_enriched_when_a_people_search_is_connected(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await live_search(session, user)
    await connect(session, user)
    body = "https://www.linkedin.com/in/amara-osei-fake\nhttps://www.linkedin.com/in/ada-lovelace"
    await send(client, body, search_id=str(search.id))
    found = {c.name: c for c in await candidates_of(session, search)}
    assert set(found) == {"Amara Osei", "Ada Lovelace"}
    assert found["Amara Osei"].profile["title"] == "Staff Engineer, Payments"
    assert found["Amara Osei"].email == "amara@lumenpay.example"
    assert len(await verbs(session, "candidate.enriched")) == 2


async def test_people_need_a_search(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    _, events = await send(client, "https://www.linkedin.com/in/someone-real")
    assert "People belong to a search" in text_of(events)
    assert await session.scalar(select(func.count()).select_from(Candidate)) == 0


async def test_asking_for_more_people_runs_the_source_job_soon(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await live_search(session, user)
    await connect(session, user)
    _, events = await send(client, "Can you find more people today?", search_id=str(search.id))
    assert "asked the Sourcer to look now" in text_of(events)
    await session.refresh(search)
    assert search.next_source_at is not None and search.next_source_at <= datetime.now(UTC)
    assert len(await verbs(session, "search.source_requested")) == 1

    draft = await live_search(session, user, status="draft")
    _, events = await send(client, "find more people", search_id=str(draft.id))
    assert "Start it first" in text_of(events)


async def test_show_the_shortlist_in_chat(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await live_search(session, user)
    # The second is the live search's suggestion chip (web/src/screens/Search.tsx).
    for asked in ("Show me the shortlist", "Show me the proposed people"):
        _, events = await send(client, asked, search_id=str(search.id))
        [card] = [e.data for e in events if e.event == "card"]
        assert card["key"] == f"people:search:{search.id}:proposed"
        assert "Nobody is waiting on you" in text_of(events)


async def test_a_profile_with_no_url_or_email_pasted_twice_is_added_once(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await live_search(session, user)
    profile = "\n".join(
        [
            "Rosa Delgado",
            "Staff Data Engineer at Lakeview",
            "Vancouver, British Columbia, Canada",
            "About",
            "Runs the pricing pipelines.",
            "Experience",
            "Staff Data Engineer",
            "Lakeview · Full-time",
            "Jan 2020 - Present · 5 yrs",
        ]
    )
    await send(client, profile, search_id=str(search.id))
    _, events = await send(client, profile, search_id=str(search.id))
    assert "already in this search" in text_of(events)
    [rosa] = await candidates_of(session, search)
    assert rosa.linkedin is None and rosa.email is None


AMARA_TEXT = "\n".join(
    [
        "Amara Osei",
        "Staff Engineer, Payments at Lumen Pay",
        "Toronto, Ontario, Canada",
        "About",
        "Leads the ledger and payouts team.",
        "Experience",
        "Staff Engineer, Payments",
        "Lumen Pay · Full-time",
        "Jan 2019 - Present · 6 yrs",
    ]
)


async def test_a_profile_with_no_url_found_again_by_a_search_stays_one_person(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    """A profile pasted without a URL or email, then returned by People Data Labs with both,
    is matched by name and current company: one candidate, with the URL and email filled in."""
    user = await make_user()
    sign_in(client, user)
    search = await live_search(session, user)
    await send(client, AMARA_TEXT, search_id=str(search.id))
    [pasted] = await candidates_of(session, search)
    assert (pasted.name, pasted.linkedin, pasted.email) == ("Amara Osei", None, None)
    assert pasted.profile["company"] == "Lumen Pay"

    await connect(session, user)
    await source(search.id, llm=FakeLLM())
    found = await candidates_of(session, search)
    amaras = [c for c in found if c.name == "Amara Osei"]
    assert [a.id for a in amaras] == [pasted.id]
    assert amaras[0].linkedin == "https://www.linkedin.com/in/amara-osei-fake"
    assert amaras[0].email == "amara@lumenpay.example"
    assert amaras[0].origin["kind"] == "paste"
    # The match didn't take one of the run's places: ten new people besides her.
    assert len(found) == 11
    [matched] = await verbs(session, "candidate.matched")
    assert matched.subject == f"candidate:{pasted.id}"
    assert matched.data["filled"] == ["linkedin", "email"]
    [searched] = await verbs(session, "people.searched")
    assert searched.data["added"] == 10


async def test_a_pasted_url_for_someone_added_without_one_stays_one_person(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    """A bare profile URL that enriches to the name and company of someone already in the search
    (added from text with no URL) fills in that person instead of adding a second one."""
    user = await make_user()
    sign_in(client, user)
    search = await live_search(session, user)
    await send(client, AMARA_TEXT, search_id=str(search.id))
    [pasted] = await candidates_of(session, search)
    await connect(session, user)

    _, events = await send(
        client, "https://www.linkedin.com/in/amara-osei-fake", search_id=str(search.id)
    )
    assert "error" not in [e.event for e in events]
    assert "already in this search" in text_of(events)
    [amara] = await candidates_of(session, search)
    assert amara.id == pasted.id
    assert amara.linkedin == "https://www.linkedin.com/in/amara-osei-fake"
    assert amara.email == "amara@lumenpay.example"
    # The removed row leaves nothing behind in the log.
    added = await verbs(session, "candidate.added")
    assert [a.subject for a in added] == [f"candidate:{pasted.id}"]
    [matched] = await verbs(session, "candidate.matched")
    assert matched.subject == f"candidate:{pasted.id}"


async def test_two_people_with_one_name_and_different_urls_are_kept_apart(
    make_user: MakeUser, session: AsyncSession
) -> None:
    from app import candidates
    from app.imports import Imported

    user = await make_user()
    search = await live_search(session, user)

    def person(url: str | None, email: str | None = None) -> Imported:
        return Imported(
            name="Sam Lee",
            email=email,
            linkedin=url,
            profile=Profile(title="Engineer", company="Northbeam"),
            kind="paste",
        )

    first, _ = await candidates.add(
        session, user, search, [person("https://www.linkedin.com/in/sam-lee-1")], actor="user"
    )
    added, already = await candidates.add(
        session,
        user,
        search,
        [person("https://www.linkedin.com/in/sam-lee-2"), person(None, "sam@northbeam.example")],
        actor="user",
    )
    # A second URL is a second person; a URL-less row with an email matches the one with no
    # email (the first) rather than the second.
    assert len(added) == 1 and already == 1
    await session.refresh(first[0])
    assert first[0].email == "sam@northbeam.example"


async def test_two_urls_that_enrich_to_one_address_keep_both_people(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    """A search holds each address once. When a pasted URL enriches to an address someone in the
    search already has (here a CSV row for the same person under another slug), the import
    still adds them, without the address, instead of failing on the unique constraint."""
    user = await make_user()
    sign_in(client, user)
    search = await live_search(session, user)
    await connect(session, user)
    session.add(
        Candidate(
            search_id=search.id,
            name="Amara Osei",
            email="amara@lumenpay.example",
            linkedin="https://www.linkedin.com/in/amara-osei-toronto",
            profile=dump(Profile(title="Staff Engineer", company="Lumen Pay")),
            origin=dump(Origin(kind="export", fetched_at=datetime.now(UTC))),
            verdicts=[],
        )
    )
    await session.commit()

    body = "https://www.linkedin.com/in/amara-osei-fake\nhttps://www.linkedin.com/in/ada-lovelace"
    _, events = await send(client, body, search_id=str(search.id))
    assert "error" not in [e.event for e in events]
    assert text_of(events).startswith("I added 2 people.")
    found = {c.linkedin: c for c in await candidates_of(session, search)}
    assert len(found) == 3
    enriched = found["https://www.linkedin.com/in/amara-osei-fake"]
    assert enriched.profile["title"] == "Staff Engineer, Payments" and enriched.email is None
    assert found["https://www.linkedin.com/in/amara-osei-toronto"].email == (
        "amara@lumenpay.example"
    )
    assert enriched.verdicts


async def test_an_instruction_with_no_profile_imports_nobody(
    client: AsyncClient, make_user: MakeUser, use_llm: UseLLM, session: AsyncSession
) -> None:
    """When the Planner hands a message that isn't a profile to import_candidates, and the model
    agrees there's no profile in it, nobody is added under the sentence as a name."""
    user = await make_user()
    sign_in(client, user)
    search = await live_search(session, user)
    not_a_profile: JsonObject = {"name": "", "email": None, "linkedin": None, "profile": {}}
    for body in ("Add Maya Okafor from Lumen", "Find more people like this", "Rosa Delgado"):
        fake = use_llm(
            FakeLLM(
                [tool_turn("import_candidates", {"notes": ""}), text_turn("Nobody to add.")],
                structured={"profile": not_a_profile},
            )
        )
        await send(client, body, search_id=str(search.id))
        [results] = [m for m in fake.seen_history[1] if isinstance(m, ToolResults)]
        assert results.results[0].is_error
        assert "couldn't find a profile in the message" in str(results.results[0].content)
    assert await candidates_of(session, search) == []
    assert await verbs(session, "candidate.added") == []


async def test_a_bare_name_is_kept_when_the_model_cant_be_asked(
    client: AsyncClient, make_user: MakeUser, use_llm: UseLLM, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await live_search(session, user)
    use_llm(
        FakeLLM(
            [tool_turn("import_candidates", {"notes": ""}), text_turn("Added.")],
            fail_structured=True,
        )
    )
    await send(client, "Rosa Delgado", search_id=str(search.id))
    assert [c.name for c in await candidates_of(session, search)] == ["Rosa Delgado"]


async def test_a_profile_the_parser_cant_read_is_read_by_the_model(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await live_search(session, user)
    body = "\n".join(
        [
            "Name: Priya Natarajan",
            "Title: Senior Backend Engineer",
            "Company: Trellis Payments",
            "Location: Toronto, Ontario, Canada",
            "Skills: Go, payments, ledger",
            "LinkedIn: https://www.linkedin.com/in/priya-natarajan-ats",
        ]
    )
    await send(client, body, search_id=str(search.id))
    [priya] = await candidates_of(session, search)
    assert priya.name == "Priya Natarajan" and priya.profile["company"] == "Trellis Payments"
    assert ("profile", "low") in llm.structured_calls


# --- the source job --------------------------------------------------------------------------


async def test_a_source_run_finds_scores_and_shows_people(
    make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    search = await live_search(session, user)
    await connect(session, user)
    llm = FakeLLM()

    message_id = await source(search.id, llm=llm)
    assert message_id is not None
    message = await session.get(Message, message_id)
    assert message is not None
    assert (message.speaker, message.channel, message.search_id) == ("sourcer", "chat", search.id)
    assert message.cards == [{"type": "people", "ref": f"search:{search.id}:proposed"}]
    assert message.body.startswith("I scored 10 people")

    found = await candidates_of(session, search)
    assert len(found) == 10
    assert all(c.origin["kind"] == "pdl" and c.origin["provider_id"] for c in found)
    assert all(c.verdicts for c in found)
    # The Sourcer's tools, in order, and its trace.
    assert llm.seen_tools[0] == [
        "import_candidates",
        "search_people",
        "enrich_profile",
        "score_candidate",
        "show_people",
    ]
    finished = await verbs(session, "source.finished")
    assert finished[0].data["status"] == "done"
    steps = await verbs(session, "run.step")
    assert [s.data["tools"][0]["name"] for s in steps if s.data["tools"]] == [
        "search_people",
        "score_candidate",
        "show_people",
    ]

    # The next run skips everyone already in the search.
    await source(search.id, llm=FakeLLM())
    again = await candidates_of(session, search)
    assert len(again) == 16  # the rest of the fake pool
    assert len({c.linkedin for c in again}) == 16
    await nothing_was_sent(session)


async def test_without_a_people_search_the_run_says_so_once(
    make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    search = await live_search(session, user)
    llm = FakeLLM()
    message_id = await source(search.id, llm=llm)
    assert message_id is not None and llm.calls == 0
    message = await session.get(Message, message_id)
    assert message is not None
    [card] = message.cards
    assert card["type"] == "notice"
    notice_row = await session.get(Log, uuid.UUID(card["ref"].removeprefix("log:")))
    assert notice_row is not None
    assert notice_row.data["fix"] == "open_settings" and notice_row.data["level"] == "info"
    assert notice_row.data["text"].startswith("Parley can't look for people for this search yet")

    assert await source(search.id, llm=llm) is None
    assert len(await verbs(session, "notice.raised")) == 1


async def test_people_waiting_to_be_scored_are_scored_without_a_search(
    make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    search = await live_search(session, user)
    session.add(
        Candidate(
            search_id=search.id,
            name="Owen Fraser",
            linkedin="https://www.linkedin.com/in/owen",
            profile=dump(
                Profile(
                    title="Senior Backend Engineer, Ledger",
                    company="Harbour Bank",
                    location="Toronto, Ontario, Canada",
                    years=9,
                    skills=["Java", "payments"],
                )
            ),
            origin=dump(Origin(kind="export", fetched_at=datetime.now(UTC))),
        )
    )
    await session.commit()
    message_id = await source(search.id, llm=FakeLLM())
    [owen] = await candidates_of(session, search)
    assert [v["result"] for v in owen.verdicts] == ["met", "met", "met", "met"]
    message = await session.get(Message, message_id)
    assert message is not None and message.body == "I scored 1 person, and 1 clears your bar."


async def test_a_refused_key_is_marked_and_explained(
    make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    search = await live_search(session, user)
    connection = await connect(session, user, key="bad-revoked-key")
    message_id = await source(search.id, llm=FakeLLM())
    await session.refresh(connection)
    assert connection.status == "failed"
    raised = [
        r for r in await verbs(session, "notice.raised") if r.data.get("kind") == "key_refused"
    ]
    assert len(raised) == 1 and raised[0].data["fix"] == "open_settings"
    message = await session.get(Message, message_id)
    assert message is not None and message.cards[-1]["type"] == "notice"
    # With the key marked failed, the next run treats the search as unconnected.
    assert await source(search.id, llm=FakeLLM()) is not None
    assert {r.data.get("kind") for r in await verbs(session, "notice.raised")} == {
        "key_refused",
        "no_people_search",
    }


async def test_an_unreachable_provider_is_explained_once_a_day_and_the_key_kept(
    make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    search = await live_search(session, user)
    connection = await connect(session, user, key="pdl-unreachable-1234")
    message_id = await source(search.id, llm=FakeLLM())
    assert message_id is not None
    await session.refresh(connection)
    assert connection.status == "ok"
    message = await session.get(Message, message_id)
    assert message is not None and message.cards[-1]["type"] == "notice"
    assert message.body.startswith("I couldn't search today.")
    [raised] = [
        r for r in await verbs(session, "notice.raised") if r.data.get("kind") == "provider_down"
    ]
    assert raised.data["fix"] is None and raised.data["provider"] == "pdl"
    assert "couldn't be reached" in raised.data["text"]
    # A second run the same day finds the same outage and stays quiet.
    assert await source(search.id, llm=FakeLLM()) is None
    assert len([r for r in await verbs(session, "notice.raised")]) == 1


async def test_a_key_revoked_after_it_was_saved_is_refused_when_searching(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    saved = await client.put("/api/connections/pdl", json={"key": "pdl-revoked-key-9876"})
    assert saved.status_code == 200, saved.text
    search = await live_search(session, user)
    await source(search.id, llm=FakeLLM())
    [row] = (await client.get("/api/connections")).json()
    assert row["provider"] == "pdl" and row["status"] == "failed"


async def test_the_daily_allowance_stops_a_run(make_user: MakeUser, session: AsyncSession) -> None:
    user = await make_user()
    search = await live_search(session, user)
    await connect(session, user)
    session.add(
        Log(
            user_id=user.id,
            actor="planner",
            verb="run.step",
            subject=f"search:{search.id}",
            data={"tokens": get_settings().search_daily_tokens},
        )
    )
    await session.commit()
    llm = FakeLLM()
    message_id = await source(search.id, llm=llm)
    assert message_id is not None and llm.calls == 0
    assert await source(search.id, llm=llm) is None  # once a day
    assert await session.scalar(select(func.count()).select_from(Candidate)) == 0


async def test_the_worker_claims_reschedules_then_sources(
    make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    search = await live_search(session, user)
    await connect(session, user)
    search.next_source_at = datetime.now(UTC) - timedelta(minutes=1)
    paused = await live_search(session, user, status="paused")
    paused.next_source_at = datetime.now(UTC) - timedelta(minutes=1)
    await session.commit()

    assert await worker.run_job(worker.SOURCE) == 1
    await session.refresh(search)
    assert search.next_source_at is not None and search.next_source_at > datetime.now(UTC)
    local = search.next_source_at.astimezone(ZoneInfo("America/Toronto"))
    assert (local.hour, local.minute) == (5, 0)
    assert len(await candidates_of(session, search)) == 10
    assert await candidates_of(session, paused) == []
    # Not due any more.
    assert await worker.run_job(worker.SOURCE) == 0


def test_next_morning_is_five_tomorrow_in_the_recruiters_zone() -> None:
    now = datetime(2026, 11, 28, 23, 30, tzinfo=UTC)  # 18:30 in Toronto
    at = next_morning("America/Toronto", now)
    assert at == datetime(2026, 11, 29, 10, 0, tzinfo=UTC)
    # Saskatchewan keeps standard time all year (UTC-6).
    assert next_morning("America/Regina", now) == datetime(2026, 11, 29, 11, 0, tzinfo=UTC)


async def test_a_paused_search_isnt_sourced(make_user: MakeUser, session: AsyncSession) -> None:
    user = await make_user()
    search = await live_search(session, user, status="paused")
    await connect(session, user)
    assert await source(search.id, llm=FakeLLM()) is None
    assert await candidates_of(session, search) == []


async def test_excluded_companies_never_reach_the_search(
    make_user: MakeUser, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The brief's excluded companies are sent to the providers, and anyone a provider returns
    from one anyway is dropped before they're added."""
    user = await make_user()
    brief = _payments_brief()
    brief["criteria"]["value"]["exclude"] = ["lumen pay", "Trellis Payments"]
    search = Search(
        user_id=user.id, title="Payments", brief=brief, status="live", next_source_at=None
    )
    session.add(search)
    await session.commit()
    await connect(session, user)
    # A provider that ignores the filter: the Sourcer's own check still holds.
    monkeypatch.setattr("app.providers.fake_people.excluded", lambda hit, exclude: False)

    await source(search.id, llm=FakeLLM())
    found = await candidates_of(session, search)
    assert found
    assert not [c.name for c in found if c.profile["company"] in ("Lumen Pay", "Trellis Payments")]


async def test_a_large_import_is_scored_in_batches_within_a_few_ticks(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    """An import scores the first batch at once; the source job catches up on the rest, one
    batch a tick, without searching again, and posts the shortlist once when it's done."""
    user = await make_user()
    sign_in(client, user)
    search = await live_search(session, user)
    await connect(session, user)
    rows = "\n".join(
        f"Person{i},Example{i},Senior Backend Engineer,Company {i},"
        f"https://www.linkedin.com/in/person-{i},Toronto"
        for i in range(80)
    )
    csv = f"First Name,Last Name,Current Title,Current Company,Profile URL,Location\n{rows}\n"
    upload = await client.post(
        "/api/files", files={"file": ("Large.csv", csv.encode(), "text/csv")}
    )
    assert upload.status_code == 201, upload.text
    r, _ = await send(
        client, "From my Recruiter project", search_id=str(search.id), files=[upload.json()["key"]]
    )
    assert r.status_code == 200

    def scored(found: list[Candidate]) -> int:
        return sum(1 for c in found if c.verdicts)

    assert scored(await candidates_of(session, search)) == 25
    await session.refresh(search)
    assert search.next_source_at is not None and search.next_source_at <= datetime.now(UTC)

    for _ in range(4):
        await worker.run_job(worker.SOURCE)
    found = await candidates_of(session, search)
    # The first tick is a full run, which also searches (10 people from the fake pool); the
    # catch-up ticks only score.
    assert len(found) == 90
    assert scored(found) == 90
    finished = await verbs(session, "source.finished")
    assert [f.data.get("catch_up", False) for f in finished] == [False, True, True]
    assert [f.data["more_to_score"] for f in finished] == [True, True, False]
    searched = [s for s in await verbs(session, "run.step") if s.data.get("tools")]
    assert sum(1 for s in searched if s.data["tools"][0]["name"] == "search_people") == 1
    # Once caught up, the search waits for tomorrow morning again.
    await session.refresh(search)
    assert search.next_source_at is not None and search.next_source_at > datetime.now(UTC)
    caught_up = await session.get(Message, uuid.UUID(finished[-1].data["message_id"]))
    assert caught_up is not None and caught_up.body.startswith("I've scored everyone you added.")
    assert caught_up.cards == [{"type": "people", "ref": f"search:{search.id}:proposed"}]
    await nothing_was_sent(session)


async def test_catching_up_stops_when_nobody_can_be_scored(
    make_user: MakeUser, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A batch that scores nobody doesn't reschedule, so a failing model can't loop."""
    from app.agents import scorer

    user = await make_user()
    search = await live_search(session, user)
    for i in range(30):
        session.add(
            Candidate(
                search_id=search.id,
                name=f"Person {i}",
                linkedin=f"https://www.linkedin.com/in/p-{i}",
                profile=dump(Profile(title="Engineer", company=f"Co {i}")),
                origin=dump(Origin(kind="export", fetched_at=datetime.now(UTC))),
            )
        )
    await session.commit()
    await source(search.id, llm=FakeLLM())
    await session.refresh(search)
    assert search.next_source_at is not None and search.next_source_at <= datetime.now(UTC)

    async def broken(*_: object, **__: object) -> object:
        raise LLMError("The model is unavailable.")

    monkeypatch.setattr(scorer, "score_one", broken)
    later = datetime.now(UTC) + timedelta(hours=8)
    search.next_source_at = later
    await session.commit()
    await source(search.id, llm=FakeLLM())
    await session.refresh(search)
    assert search.next_source_at == later
    last = (await verbs(session, "source.finished"))[-1]
    assert last.data["catch_up"] is True and last.data["more_to_score"] is False


async def test_both_providers_are_searched_in_order_and_nobody_is_added_twice(
    make_user: MakeUser, session: AsyncSession
) -> None:
    """People Data Labs first; when it runs short, Apollo, whose first hits are the same people
    and are skipped."""
    user = await make_user()
    search = await live_search(session, user)
    await connect(session, user, key="pdl-short-key-1234")
    session.add(
        Connection(
            user_id=user.id,
            provider="apollo",
            handle="Key ending 5678",
            secret=crypto.seal("apollo-key-5678"),
        )
    )
    await session.commit()
    await source(search.id, llm=FakeLLM())
    found = await candidates_of(session, search)
    assert len(found) == 10
    kinds = [c.origin["kind"] for c in found]
    assert (kinds.count("pdl"), kinds.count("apollo")) == (4, 6)
    assert len({c.linkedin for c in found}) == 10
    assert len({c.origin["provider_id"] for c in found}) == 10
    [searched] = await verbs(session, "people.searched")
    assert searched.data["providers"] == ["People Data Labs", "Apollo"]
