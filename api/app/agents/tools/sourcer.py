"""The Sourcer's tools (plan section 7.3): import, search, enrich, score and show people.

Each tool is a thin wrapper over the functions the cards and the worker use (`app.candidates`,
`app.agents.scorer`, `app.providers.people`), so a person added in chat and one found overnight
are stored, de-duplicated, scored and logged the same way. The Planner shares
`import_candidates` and `show_people` (a recruiter's message always goes to the Planner, which
hands work over through the same functions).
"""

import uuid
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app import candidates, imports
from app.agents import profiles, scorer
from app.agents.runtime import (
    JsonObject,
    LLMError,
    RunContext,
    Tool,
    ToolFailed,
    Usage,
    day_start,
)
from app.cards import notice, people
from app.cards.base import CardNotFound, parse_ref
from app.imports import Imported
from app.log import subject, write_log
from app.providers import storage
from app.providers.people import (
    NAMES,
    PeopleProvider,
    PersonHit,
    ProviderError,
    excluded,
    providers_for,
    query_from_brief,
)
from app.shapes import Brief, Profile, Rules
from app.tables import Candidate, Connection, Log, Search

# People one search_people call adds at most, and pages it reads from each provider.
SEARCH_LIMIT = 25
MAX_PAGES = 3
ENRICH_ON_IMPORT = 10


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ImportInput(Input):
    notes: str = Field("", description="Anything the recruiter said about these people")


class SearchInput(Input):
    limit: int = Field(20, description="How many new people to add, up to 25")


class EnrichInput(Input):
    candidate_id: str


class ScoreInput(Input):
    candidate_ids: list[str] = Field(description="Ids of people in this search, up to 25")


class ShowPeopleInput(Input):
    filter: people.Filter = Field(
        "proposed",
        description="proposed (clear the bar and wait for a decision), new (everyone waiting), "
        "approved, skipped, contacted, declined or all",
    )
    limit: int | None = Field(None, description="How many rows, up to 100; 20 when left out")


def _search(ctx: RunContext) -> Search:
    if ctx.search is None:
        raise ToolFailed(
            "People belong to a search, and this conversation has none. Ask the recruiter to "
            "open the search they're for, or to paste a job description first."
        )
    if ctx.search.status == "closed":
        raise ToolFailed("This search is closed, so people can't be added or scored.")
    return ctx.search


def _people(n: int) -> str:
    return "1 person" if n == 1 else f"{n} people"


async def _spend_bulk(ctx: RunContext, task: str, usage: Usage) -> None:
    await ctx.spend(task, usage, counts_toward_run=False)


async def score(ctx: RunContext, search: Search, rows: list[Candidate]) -> scorer.Batch:
    return await scorer.score_all(
        ctx.session,
        ctx.user,
        search,
        rows,
        ctx.llm,
        spend=lambda task, usage: _spend_bulk(ctx, task, usage),
        actor=ctx.role,
        run_id=ctx.run_id,
    )


def _score_view(batch: scorer.Batch) -> JsonObject:
    return {
        "scored": [
            {"id": r.candidate_id, "name": r.name, "fit": r.fit, "proposed": r.proposed}
            for r in batch.results
            if r.error is None
        ],
        "failed": [{"id": r.candidate_id, "error": r.error} for r in batch.results if r.error],
        "stopped_for_the_day": batch.capped,
    }


# --- import_candidates -----------------------------------------------------------------------


def _looks_like_profile(text: str) -> bool:
    lowered = {line.strip().lower() for line in text.splitlines()}
    return (
        "linkedin.com/in/" in text.lower()
        or "top skills" in lowered
        or ("experience" in lowered and ({"about", "summary"} & lowered != set()))
    )


async def _from_profile_text(
    ctx: RunContext, text: str, kind: imports.Kind, label: str
) -> imports.Parsed:
    """A pasted profile or a profile PDF's text, read by the parser and, when it can't, by
    the model."""
    if kind == "pdf":
        found = imports.parse_linkedin_pdf(text)
        parsed = imports.Parsed(people=[found] if found else [])
    else:
        parsed = imports.parse_profile_text(text)
    url_list = parsed.people and all(not p.profile.title and p.linkedin for p in parsed.people)
    if parsed.people and (url_list or not profiles.thin(parsed.people[0])):
        return parsed
    model_failed = False
    try:
        read, usage = await profiles.read_profile(ctx.llm, text, kind)
    except LLMError:
        read, usage, model_failed = None, None, True
    if usage is not None:
        await ctx.spend("profile", usage)
    if read is not None:
        return imports.Parsed(people=[read], problems=parsed.problems)
    # The model said this isn't a profile. A thin parse is only kept when it holds a LinkedIn
    # URL (enrichment can fill it in) or when the model couldn't be asked at all; otherwise a
    # line such as "Find more people like this" would be added as a person by that name.
    if parsed.people and (model_failed or parsed.people[0].linkedin):
        return parsed
    return imports.Parsed(problems=[f"Parley couldn't find a profile in {label}."])


async def import_candidates(ctx: RunContext, args: ImportInput) -> JsonObject:
    search = _search(ctx)
    keys: list[str] = list(ctx.inputs.get("files", []))
    body = str(ctx.inputs.get("body", "")).strip()
    found: list[Imported] = []
    problems: list[str] = []
    dropped = 0
    sources: list[str] = []

    for key in keys:
        stored = await run_in_threadpool(storage.get, ctx.user.id, key)
        if stored is None:
            continue
        label = f'"{stored.name}"'
        is_csv = stored.content_type == "text/csv" or stored.name.lower().endswith(".csv")
        if is_csv:
            parsed = imports.parse_csv(stored.text)
        elif stored.content_type == "application/pdf":
            parsed = await _from_profile_text(ctx, stored.text, "pdf", label)
        elif imports.parse_csv(stored.text).people:
            parsed = imports.parse_csv(stored.text)
        else:
            parsed = await _from_profile_text(ctx, stored.text, "paste", label)
        found.extend(parsed.people)
        problems.extend(f"{stored.name}: {p}" for p in parsed.problems)
        dropped += parsed.dropped_emails
        sources.append(stored.name)

    # The message itself is a profile (or a list of profile URLs) when there are no files, or
    # when it clearly holds one; otherwise it's the recruiter's note about the files.
    if body and (not keys or _looks_like_profile(body)):
        parsed = await _from_profile_text(ctx, body, "paste", "the message")
        found.extend(parsed.people)
        problems.extend(parsed.problems)
        dropped += parsed.dropped_emails
        sources.append("the message")

    if not found:
        raise ToolFailed(
            " ".join(problems)
            or "The latest message has no profile, LinkedIn URL, profile PDF or CSV to import."
        )

    ctx.status(f"Adding {_people(len(found))}")
    added, already = await candidates.add(
        ctx.session, ctx.user, search, found, actor=ctx.role, run_id=ctx.run_id
    )

    # A paste of bare profile URLs has nothing to score yet: fill those in first when a people
    # search is connected.
    enriched = 0
    bare = [c for c in added if not c.profile.get("title") and c.linkedin][:ENRICH_ON_IMPORT]
    if bare:
        connected = await providers_for(ctx.session, ctx.user)
        for c in bare if connected else []:
            ctx.status(f"Filling in {c.name}'s profile")
            if await _enrich(ctx, c, connected):
                enriched += 1
                # A bare URL can turn out to be someone already in the search by name and
                # company (first added from text with no URL): keep that person, with the URL.
                if await candidates.fold_into_match(
                    ctx.session, ctx.user, search, c, actor=ctx.role, run_id=ctx.run_id
                ):
                    added.remove(c)
                    already += 1

    if added:
        ctx.status(f"Scoring {_people(len(added[: scorer.BATCH]))}")
    batch = await score(ctx, search, added) if added else scorer.Batch([])
    waiting = max(0, len(added) - len(batch.results))
    if waiting and search.status == "live":
        # The source job scores the rest on its next tick.
        search.next_source_at = datetime.now(UTC)

    await write_log(
        ctx.session,
        user_id=ctx.user.id,
        actor=ctx.role,
        verb="candidates.imported",
        subject=subject("search", search.id),
        run_id=ctx.run_id,
        data={
            "sources": sources,
            "added": len(added),
            "already_in_search": already,
            "dropped_personal_emails": dropped,
            "problems": problems[:20],
        },
    )
    view = _score_view(batch)
    return {
        "search_id": str(search.id),
        "added": len(added),
        "already_in_search": already,
        "enriched": enriched,
        "not_scored_yet": waiting + len(view["failed"]),
        "proposed": sum(1 for s in view["scored"] if s["proposed"]),
        "line": Brief.model_validate(search.brief).line.value,
        "problems": problems[:20],
        "candidate_ids": [str(c.id) for c in added],
        **view,
    }


# --- search_people ---------------------------------------------------------------------------


def _imported(hit: PersonHit) -> Imported:
    return Imported(
        name=hit.name,
        email=hit.email,
        linkedin=hit.linkedin,
        profile=Profile(
            title=hit.title[:200],
            company=hit.company[:200],
            location=hit.location[:200],
            years=hit.years,
            summary=hit.summary[:2000],
            skills=hit.skills[:30],
            career=hit.career[:20],
        ),
        kind="export",
    )


async def _provider_down(ctx: RunContext, connection_provider: str, search: Search) -> None:
    """A provider that couldn't be reached or failed the request, with the key still good. The
    connection stays `ok` (Settings can't fix an outage), and the recruiter gets one notice a
    day per provider, so a search that found nobody because of it doesn't look like a quiet
    morning."""
    tz = Rules.model_validate(ctx.user.rules).quiet_hours.tz
    already = await ctx.session.scalar(
        select(Log.id)
        .where(
            Log.user_id == ctx.user.id,
            Log.verb == notice.RAISED,
            Log.subject == subject("search", search.id),
            Log.data["kind"].astext == "provider_down",
            Log.data["provider"].astext == connection_provider,
            Log.created_at >= day_start(tz),
        )
        .limit(1)
    )
    if already is not None:
        return
    await notice.raise_notice(
        ctx.session,
        ctx.user,
        level="warning",
        text=f"{NAMES[connection_provider]} couldn't be reached, so Parley found nobody new "
        "there this time. Your key is fine. Parley will search again on the next run.",
        search_id=search.id,
        actor=ctx.role,
        run_id=ctx.run_id,
        data={"kind": "provider_down", "provider": connection_provider},
    )


async def _key_refused(ctx: RunContext, connection_provider: str, search: Search) -> None:
    row = await ctx.session.scalar(
        select(Connection).where(
            Connection.user_id == ctx.user.id, Connection.provider == connection_provider
        )
    )
    if row is None or row.status == "failed":
        return
    row.status = "failed"
    name = NAMES[connection_provider]
    await write_log(
        ctx.session,
        user_id=ctx.user.id,
        actor=ctx.role,
        verb="connection.failed",
        subject=subject("connection", row.id),
        run_id=ctx.run_id,
        data={"provider": connection_provider},
    )
    await notice.raise_notice(
        ctx.session,
        ctx.user,
        level="warning",
        text=f"{name} refused your key, so Parley stopped searching there. Check the key in "
        "Settings.",
        fix="open_settings",
        search_id=search.id,
        actor=ctx.role,
        run_id=ctx.run_id,
        data={"kind": "key_refused", "provider": connection_provider},
    )


async def search_people(ctx: RunContext, args: SearchInput) -> JsonObject:
    search = _search(ctx)
    limit = max(1, min(SEARCH_LIMIT, args.limit))
    connected = await providers_for(ctx.session, ctx.user)
    if not connected:
        raise ToolFailed(
            "No people search is connected. The recruiter can add a People Data Labs or Apollo "
            "key in Settings, or add people from LinkedIn in this conversation."
        )
    query = query_from_brief(Brief.model_validate(search.brief))
    if not query.titles and not query.keywords:
        raise ToolFailed("The brief has no job titles or must-haves to search for.")

    seen = await candidates.known(ctx.session, search)
    fresh: list[PersonHit] = []
    # Hits that are someone already in the search by name and company (added from a profile
    # with no URL or email). They don't count toward the limit, and `candidates.add` fills
    # their URL and email into the existing row instead of adding them again.
    matched: list[PersonHit] = []
    errors: list[str] = []
    searched: list[str] = []
    for connection, provider in connected:
        if len(fresh) >= limit:
            break
        ctx.status(f"Searching {provider.name}")
        cursor: str | None = None
        try:
            for _ in range(MAX_PAGES):
                page = await provider.search(query, limit=limit, cursor=cursor)
                for hit in page.hits:
                    if (
                        not hit.name
                        # The providers are asked to leave these out; this holds when one
                        # doesn't (a renamed company, a provider that ignores the filter).
                        or excluded(hit, query.exclude)
                        or seen.has(hit.linkedin, hit.email, hit.provider_id)
                    ):
                        continue
                    same = seen.same_person(hit.name, hit.company, hit.linkedin, hit.email)
                    (matched if same is not None else fresh).append(hit)
                    seen.remember(
                        uuid.uuid4(),
                        name=hit.name,
                        company=hit.company,
                        linkedin=hit.linkedin,
                        email=hit.email,
                        provider_id=hit.provider_id,
                    )
                    if len(fresh) >= limit:
                        break
                cursor = page.cursor
                if len(fresh) >= limit or not cursor:
                    break
            searched.append(provider.name)
        except ProviderError as e:
            errors.append(str(e))
            if e.rejected:
                await _key_refused(ctx, connection.provider, search)
            else:
                await _provider_down(ctx, connection.provider, search)

    # A failed provider isn't a failed tool: what it wrote (a refused key marked on the
    # connection, its notice) has to stay, and the model reads the errors from the result.

    added, already = await candidates.add(
        ctx.session,
        ctx.user,
        search,
        [_imported(h) for h in fresh + matched],
        actor=ctx.role,
        run_id=ctx.run_id,
        provider_ids=[h.provider_id for h in fresh + matched],
        kinds=[h.provider for h in fresh + matched],
    )
    await write_log(
        ctx.session,
        user_id=ctx.user.id,
        actor=ctx.role,
        verb="people.searched",
        subject=subject("search", search.id),
        run_id=ctx.run_id,
        data={"providers": searched, "added": len(added), "errors": errors},
    )
    return {
        "added": [
            {
                "id": str(c.id),
                "name": c.name,
                "title": c.profile.get("title", ""),
                "company": c.profile.get("company", ""),
                "thin": not c.profile.get("title") and not c.profile.get("career"),
            }
            for c in added
        ],
        "already_in_search": already,
        "searched": searched,
        "errors": errors,
    }


# --- enrich_profile --------------------------------------------------------------------------


async def _email_taken(ctx: RunContext, c: Candidate, email: str) -> bool:
    """Whether another candidate in the search already has this address. A search holds each
    address once (`unique (search_id, email)`), so two LinkedIn slugs for one person, or a CSV
    row and a pasted URL, can enrich to the same address: the second keeps no email rather
    than failing the whole import on the constraint. The query autoflushes, so an address
    given to someone earlier in the same import counts."""
    other = await ctx.session.scalar(
        select(Candidate.id)
        .where(
            Candidate.search_id == c.search_id,
            Candidate.email == email.lower(),
            Candidate.id != c.id,
        )
        .limit(1)
    )
    return other is not None


async def _enrich(
    ctx: RunContext, c: Candidate, connected: list[tuple[Connection, PeopleProvider]]
) -> bool:
    profile = Profile.model_validate(c.profile)
    for _, provider in connected:
        try:
            hit = await provider.enrich(
                linkedin=c.linkedin,
                email=c.email,
                name=c.name if profile.company else None,
                company=profile.company or None,
                provider_id=c.origin.get("provider_id")
                if c.origin.get("kind") == provider.key
                else None,
            )
        except ProviderError:
            continue
        if hit is None:
            continue
        merged = candidates.merge_profile(profile, _imported(hit).profile)
        c.profile = merged.model_dump(mode="json", by_alias=True)
        if not c.email and hit.email and not await _email_taken(ctx, c, hit.email):
            c.email = hit.email.lower()
        if hit.name and not profile.title and imports.name_from_slug(c.linkedin or "") == c.name:
            c.name = hit.name
        await write_log(
            ctx.session,
            user_id=ctx.user.id,
            actor=ctx.role,
            verb="candidate.enriched",
            subject=subject("candidate", c.id),
            run_id=ctx.run_id,
            data={"provider": provider.key},
        )
        return True
    return False


async def enrich_profile(ctx: RunContext, args: EnrichInput) -> JsonObject:
    search = _search(ctx)
    try:
        [c] = await candidates.in_search(ctx.session, search, [uuid.UUID(args.candidate_id)])
    except (ValueError, CardNotFound):
        raise ToolFailed(f"{args.candidate_id} isn't a candidate in this search.") from None
    connected = await providers_for(ctx.session, ctx.user)
    if not connected:
        raise ToolFailed("No people search is connected, so there's nothing to enrich from.")
    ctx.status(f"Filling in {c.name}'s profile")
    if not await _enrich(ctx, c, connected):
        raise ToolFailed(f"Neither provider had more on {c.name}.")
    return {"id": str(c.id), "name": c.name, "profile": c.profile, "email": c.email}


# --- score_candidate -------------------------------------------------------------------------


async def score_candidate(ctx: RunContext, args: ScoreInput) -> JsonObject:
    search = _search(ctx)
    if not args.candidate_ids:
        raise ToolFailed("Pass at least one candidate id.")
    if len(args.candidate_ids) > scorer.BATCH:
        raise ToolFailed(f"Score up to {scorer.BATCH} people per call.")
    try:
        ids = [uuid.UUID(i) for i in args.candidate_ids]
        rows = await candidates.in_search(ctx.session, search, list(dict.fromkeys(ids)))
    except (ValueError, CardNotFound):
        raise ToolFailed("Some of those ids aren't candidates in this search.") from None
    brief = Brief.model_validate(search.brief)
    if not brief.rubric.value:
        raise ToolFailed("The brief has no rubric to score against yet.")
    ctx.status(f"Scoring {_people(len(rows))}")
    batch = await score(ctx, search, rows)
    return {"line": brief.line.value, **_score_view(batch)}


# --- show_people -----------------------------------------------------------------------------


async def show_people(ctx: RunContext, args: ShowPeopleInput) -> JsonObject:
    if ctx.search is None:
        raise ToolFailed("There's no search in this conversation to show people from.")
    limit = None if args.limit is None else max(1, min(people.MAX_LIMIT, args.limit))
    ref = people.ref_of(ctx.search, args.filter, limit)
    ctx.show(people.TYPE, ref)
    card = await people.load(ctx.session, ctx.user, parse_ref(ref))
    return {
        "shown": f"{people.TYPE}:{ref}",
        "total": card.total,
        "counts": card.counts.model_dump(),
    }


IMPORT = Tool(
    "import_candidates",
    "Add the people in the recruiter's latest message to this search and score them: a pasted "
    "LinkedIn profile, LinkedIn profile URLs (one per line), an attached LinkedIn profile PDF, "
    "or an attached CSV export from LinkedIn Recruiter or Sales Navigator. People already in "
    "the search are skipped, and personal email addresses are left out.",
    ImportInput,
    import_candidates,
)
SHOW_PEOPLE = Tool(
    "show_people",
    "Show the people card for this search in your reply, filtered and sorted by fit.",
    ShowPeopleInput,
    show_people,
)

TOOLS = [
    IMPORT,
    Tool(
        "search_people",
        "Search People Data Labs or Apollo on the recruiter's key with the brief's titles, "
        "locations and must-haves, and add the people found who aren't in the search yet.",
        SearchInput,
        search_people,
    ),
    Tool(
        "enrich_profile",
        "Fill in a candidate's thin profile (title, career, skills, work email) from the "
        "connected people search, by their LinkedIn URL or email.",
        EnrichInput,
        enrich_profile,
    ),
    Tool(
        "score_candidate",
        "Score people in this search against every rubric line, with evidence from their "
        "profile, and save the verdicts. Up to 25 at a time.",
        ScoreInput,
        score_candidate,
    ),
    SHOW_PEOPLE,
]
