"""The Sourcer's tools (`.docs/agent-runtime.md` section 4.2): search, add, import, enrich and
score people.

Each tool is a thin wrapper over the domain functions (`app.people`, `app.candidates`,
`app.agents.scorer`, `app.providers.people`), so a person added in chat and one found by a
sourcing round are stored, de-duplicated against the recruiter's people, and scored the same
way. The Planner shares `import_people`.

`search_people` only reads the providers: what it finds waits in the run (`ctx.inputs["hits"]`)
until `add_candidates` merges the chosen hits into `person` rows and creates candidates. Every
record a provider returns, and every enrichment, is charged to the search's provider credits.

The Sourcer never writes in a thread. Provider failures and what the round found go back to the
activity in `ctx.inputs` (`provider_errors`, `rejected`, `scored`), which decides what to post.
"""

import uuid

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app import candidates, imports, people, signals
from app.agents import profiles, scorer
from app.agents.runtime import Effect, JsonObject, LLMError, RunContext, Tool, ToolFailed, Usage
from app.cards.base import CardNotFound
from app.imports import Imported
from app.people import Incoming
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
from app.shapes import Brief, FileRef, OriginKind, Profile
from app.tables import Candidate, Connection, Person, Search

# People one search_people call adds at most, and pages it reads from each provider.
SEARCH_LIMIT = 25
MAX_PAGES = 3
ENRICH_ON_IMPORT = 10


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ImportInput(Input):
    notes: str = Field("", description="Anything the recruiter said about these people")


class SearchInput(Input):
    limit: int = Field(20, description="How many new people to look for, up to 25")


class AddInput(Input):
    hit_ids: list[str] = Field(description="Ids of people search_people found, up to 25")


class EnrichInput(Input):
    candidate_id: str


class ScoreInput(Input):
    candidate_ids: list[str] = Field(description="Ids of people in this search, up to 25")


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


async def score(
    ctx: RunContext, search: Search, rows: list[tuple[Candidate, Person]]
) -> scorer.Batch:
    batch = await scorer.score_all(
        ctx.session,
        ctx.user,
        search,
        rows,
        ctx.llm,
        spend=lambda task, usage: _spend_bulk(ctx, task, usage),
        run_id=ctx.run_id,
    )
    scored = ctx.inputs.setdefault("scored", {})
    for c, p in rows:
        if c.fit is not None:
            outcome = await candidates.propose(
                ctx.session, ctx.user, search, c, p, run_id=ctx.run_id
            )
            scored[str(c.id)] = outcome
    return batch


def incoming(person: Imported, file: FileRef | None = None) -> Incoming:
    return Incoming(
        name=person.name,
        email=person.email,
        linkedin=person.linkedin,
        profile=person.profile,
        kind=person.kind,
        file=file,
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


# --- import_people ---------------------------------------------------------------------------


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


def _file_keys(ctx: RunContext) -> list[str]:
    keys: list[str] = []
    for item in ctx.inputs.get("files", []):
        keys.append(str(item["key"]) if isinstance(item, dict) else str(item))
    return keys


async def import_people(ctx: RunContext, args: ImportInput) -> JsonObject:
    search = _search(ctx)
    keys = _file_keys(ctx)
    body = str(ctx.inputs.get("body", "")).strip()
    found: list[Incoming] = []
    problems: list[str] = []
    dropped = 0
    sources: list[str] = []

    for key in keys:
        stored = await run_in_threadpool(storage.get, ctx.user.id, key)
        if stored is None:
            continue
        ref = FileRef(key=stored.key, name=stored.name)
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
        found.extend(
            incoming(p, ref if p.kind in ("pdf", "export") else None) for p in parsed.people
        )
        problems.extend(f"{stored.name}: {p}" for p in parsed.problems)
        dropped += parsed.dropped_emails
        sources.append(stored.name)

    # The message itself is a profile (or a list of profile URLs) when there are no files, or
    # when it clearly holds one; otherwise it's the recruiter's note about the files.
    if body and (not keys or _looks_like_profile(body)):
        parsed = await _from_profile_text(ctx, body, "paste", "the message")
        found.extend(incoming(p) for p in parsed.people)
        problems.extend(parsed.problems)
        dropped += parsed.dropped_emails
        sources.append("the message")

    if not found:
        raise ToolFailed(
            " ".join(problems)
            or "The latest message has no profile, LinkedIn URL, profile PDF or CSV to import."
        )

    # A paste of bare profile URLs has nothing to score yet: fill those in first when a people
    # search is connected, before matching, so someone already pasted without their URL is
    # found again rather than added twice.
    enriched = 0
    bare_urls = [i for i in found if i.linkedin and not i.profile.title]
    connected_now = await providers_for(ctx.session, ctx.user) if bare_urls else []
    for item in bare_urls[:ENRICH_ON_IMPORT] if connected_now else []:
        ctx.status(f"Filling in {item.name}'s profile")
        if await _enrich_incoming(ctx, item, connected_now):
            enriched += 1

    ctx.status(f"Adding {_people(len(found))}")
    result = await people.add_to_search(
        ctx.session, search, found, actor="parley", run_id=ctx.run_id
    )
    added = [(c, await _person(ctx, c)) for c in result.candidates]
    already = result.already

    bare = [(c, p) for c, p in added if not p.profile.get("title") and p.linkedin]
    if bare:
        connected = await providers_for(ctx.session, ctx.user)
        for _, p in bare[:ENRICH_ON_IMPORT] if connected else []:
            ctx.status(f"Filling in {p.name}'s profile")
            if await _enrich(ctx, p, connected):
                enriched += 1

    if added:
        ctx.status(f"Scoring {_people(len(added[: scorer.BATCH]))}")
    batch = await score(ctx, search, added) if added else scorer.Batch([])
    waiting = max(0, len(added) - len(batch.results))
    if waiting and search.status == "running":
        # The search's workflow scores the rest on its next round.
        signals.queue(ctx.session, signals.search_workflow(search.id), "find_more")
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
        "candidate_ids": [str(c.id) for c, _ in added],
        **view,
    }


# --- search_people ---------------------------------------------------------------------------


async def _person(ctx: RunContext, c: Candidate) -> Person:
    person = await ctx.session.get(Person, c.person_id)
    assert person is not None
    return person


def _profile(hit: PersonHit) -> Profile:
    return Profile(
        title=hit.title[:200],
        company=hit.company[:200],
        location=hit.location[:200],
        years=hit.years,
        summary=hit.summary[:2000],
        skills=hit.skills[:30],
        career=hit.career[:20],
    )


def _hit(hit: PersonHit) -> Incoming:
    kind: OriginKind = "apollo" if hit.provider == "apollo" else "pdl"
    return Incoming(
        name=hit.name,
        email=hit.email,
        linkedin=hit.linkedin,
        profile=_profile(hit),
        kind=kind,
        provider_id=hit.provider_id,
    )


def _provider_down(ctx: RunContext, connection_provider: str) -> None:
    """A provider that couldn't be reached, with the key still good: the connection stays `ok`,
    and the round tries again next time."""
    ctx.inputs.setdefault("provider_errors", []).append(connection_provider)


async def _key_refused(ctx: RunContext, connection_provider: str, search: Search) -> None:
    """The provider refused the key: the connection is marked failed, which shows in Needs you
    with its fix."""
    from app.sending import mark_connection_failed

    row = await ctx.session.scalar(
        select(Connection).where(
            Connection.user_id == ctx.user.id, Connection.provider == connection_provider
        )
    )
    if row is None:
        return
    name = NAMES[connection_provider]
    await mark_connection_failed(
        ctx.session, row, f"{name} refused your key. Check it in Settings."
    )
    ctx.inputs.setdefault("rejected", []).append(connection_provider)


def _hit_view(hit_id: str, hit: PersonHit) -> JsonObject:
    return {
        "hit_id": hit_id,
        "name": hit.name,
        "title": hit.title,
        "company": hit.company,
        "location": hit.location,
        "years": hit.years,
        "skills": hit.skills[:8],
        "has_email": bool(hit.email),
        "has_linkedin": bool(hit.linkedin),
    }


def _hits(ctx: RunContext) -> dict[str, PersonHit]:
    found: dict[str, PersonHit] = ctx.inputs.setdefault("hits", {})
    return found


async def search_people(ctx: RunContext, args: SearchInput) -> JsonObject:
    search = _search(ctx)
    from app.agents import credits

    left = await credits.remaining(ctx)
    limit = max(1, min(SEARCH_LIMIT, args.limit, left if left is not None else SEARCH_LIMIT))
    connected = await providers_for(ctx.session, ctx.user)
    if not connected:
        raise ToolFailed(
            "No people search is connected. The recruiter can add a People Data Labs or Apollo "
            "key in Settings, or add people from LinkedIn in this conversation."
        )
    query = query_from_brief(Brief.model_validate(search.brief))
    if not query.titles and not query.keywords:
        raise ToolFailed("The brief has no job titles or must-haves to search for.")

    in_search = set(
        (
            await ctx.session.scalars(
                select(Candidate.person_id).where(Candidate.search_id == search.id)
            )
        ).all()
    )
    hits = _hits(ctx)
    seen: set[str] = {m for h in hits.values() for m in (h.linkedin, h.email, h.provider_id) if m}
    fresh: list[tuple[str, PersonHit]] = []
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
                ctx.charge(len(page.hits))
                for hit in page.hits:
                    marks = {m for m in (hit.linkedin, hit.email, hit.provider_id) if m}
                    if (
                        not hit.name
                        # The providers are asked to leave these out; this holds when one
                        # doesn't (a renamed company, a provider that ignores the filter).
                        or excluded(hit, query.exclude)
                        or marks & seen
                    ):
                        continue
                    seen |= marks
                    known = await people.find(
                        ctx.session,
                        ctx.user.id,
                        email=hit.email,
                        linkedin=hit.linkedin,
                        provider_id=hit.provider_id,
                        name=hit.name,
                        company=hit.company,
                    )
                    if known is not None and known.id in in_search:
                        continue
                    hit_id = f"h{len(hits) + 1}"
                    hits[hit_id] = hit
                    fresh.append((hit_id, hit))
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
                _provider_down(ctx, connection.provider)

    # A failed provider isn't a failed tool: what it wrote (a refused key marked on the
    # connection) has to stay, and the model reads the errors from the result.
    return {
        "found": [_hit_view(hit_id, hit) for hit_id, hit in fresh],
        "searched": searched,
        "errors": errors,
    }


async def add_candidates(ctx: RunContext, args: AddInput) -> JsonObject:
    search = _search(ctx)
    hits = _hits(ctx)
    ids = list(dict.fromkeys(i.strip() for i in args.hit_ids if i.strip()))
    if not ids:
        raise ToolFailed("Pass at least one hit id from search_people.")
    if len(ids) > SEARCH_LIMIT:
        raise ToolFailed(f"Add up to {SEARCH_LIMIT} people per call.")
    unknown = [i for i in ids if i not in hits]
    if unknown:
        raise ToolFailed(f"{', '.join(unknown)} aren't hits from search_people in this run.")
    result = await people.add_to_search(
        ctx.session, search, [_hit(hits[i]) for i in ids], actor="parley", run_id=ctx.run_id
    )
    added = [(c, await _person(ctx, c)) for c in result.candidates]
    return {
        "added": [
            {
                "id": str(c.id),
                "name": p.name,
                "title": p.profile.get("title", ""),
                "company": p.profile.get("company", ""),
                "thin": not p.profile.get("title") and not p.profile.get("career"),
            }
            for c, p in added
        ],
        "already_in_search": result.already,
    }


# --- enrich_profile --------------------------------------------------------------------------


async def _email_taken(ctx: RunContext, p: Person, email: str) -> bool:
    """Whether another of the recruiter's people already has this address (it's unique per
    recruiter): the second keeps no email rather than failing on the constraint."""
    other = await ctx.session.scalar(
        select(Person.id)
        .where(Person.user_id == p.user_id, Person.email == email.lower(), Person.id != p.id)
        .limit(1)
    )
    return other is not None


async def _enrich_incoming(
    ctx: RunContext, item: Incoming, connected: list[tuple[Connection, PeopleProvider]]
) -> bool:
    """Fill in a pasted profile URL from the first people search that knows it."""
    for _, provider in connected:
        try:
            hit = await provider.enrich(
                linkedin=item.linkedin, email=item.email, name=None, company=None, provider_id=None
            )
        except ProviderError:
            continue
        ctx.charge(1)
        if hit is None:
            continue
        item.profile = people.merge_profile(item.profile, _profile(hit))
        item.email = item.email or (hit.email.lower() if hit.email else None)
        if hit.name and imports.name_from_slug(item.linkedin or "") == item.name:
            item.name = hit.name
        return True
    return False


async def _enrich(
    ctx: RunContext, p: Person, connected: list[tuple[Connection, PeopleProvider]]
) -> bool:
    profile = Profile.model_validate(p.profile)
    for _, provider in connected:
        try:
            hit = await provider.enrich(
                linkedin=p.linkedin,
                email=p.email,
                name=p.name if profile.company else None,
                company=profile.company or None,
                provider_id=p.origin.get("provider_id")
                if p.origin.get("kind") == provider.key
                else None,
            )
        except ProviderError:
            continue
        ctx.charge(1)
        if hit is None:
            continue
        merged = people.merge_profile(profile, _profile(hit))
        p.profile = merged.model_dump(mode="json", by_alias=True)
        if not p.email and hit.email and not await _email_taken(ctx, p, hit.email):
            p.email = hit.email.lower()
        if hit.name and not profile.title and imports.name_from_slug(p.linkedin or "") == p.name:
            p.name = hit.name
        await ctx.session.flush()
        return True
    return False


async def enrich_profile(ctx: RunContext, args: EnrichInput) -> JsonObject:
    search = _search(ctx)
    try:
        [(c, p)] = await candidates.in_search(ctx.session, search, [uuid.UUID(args.candidate_id)])
    except (ValueError, CardNotFound):
        raise ToolFailed(f"{args.candidate_id} isn't a candidate in this search.") from None
    connected = await providers_for(ctx.session, ctx.user)
    if not connected:
        raise ToolFailed("No people search is connected, so there's nothing to enrich from.")
    ctx.status(f"Filling in {p.name}'s profile")
    if not await _enrich(ctx, p, connected):
        raise ToolFailed(f"Neither provider had more on {p.name}.")
    return {"id": str(c.id), "name": p.name, "profile": p.profile, "email": p.email}


# --- score -----------------------------------------------------------------------------------


async def score_people(ctx: RunContext, args: ScoreInput) -> JsonObject:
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


SPEND: frozenset[Effect] = frozenset({"external", "spend"})

IMPORT = Tool(
    "import_people",
    "Add the people in the recruiter's latest message to this search and score them: a pasted "
    "LinkedIn profile, LinkedIn profile URLs (one per line), an attached LinkedIn profile PDF, "
    "or an attached CSV export from LinkedIn Recruiter or Sales Navigator. People already in "
    "the search are skipped, and personal email addresses are left out.",
    ImportInput,
    import_people,
    frozenset({"write", "signal", "external", "spend"}),
    "search",
)

TOOLS = [
    IMPORT,
    Tool(
        "search_people",
        "Search People Data Labs or Apollo on the recruiter's key with the brief's titles, "
        "locations and must-haves. Returns people not in the search yet, each with a hit id for "
        "add_candidates. Every record returned uses a provider credit.",
        SearchInput,
        search_people,
        SPEND,
        "search",
    ),
    Tool(
        "add_candidates",
        "Add people search_people found to this search, merging anyone the recruiter already "
        "knows.",
        AddInput,
        add_candidates,
        frozenset({"write"}),
        "search",
    ),
    Tool(
        "enrich_profile",
        "Fill in a candidate's thin profile (title, career, skills, work email) from the "
        "connected people search, by their LinkedIn URL or email. Uses a provider credit.",
        EnrichInput,
        enrich_profile,
        frozenset({"write", "external", "spend"}),
        "search",
    ),
    Tool(
        "score",
        "Score people in this search against every rubric line, with evidence from their "
        "profile. Up to 25 at a time. People who reach the line are proposed to the recruiter.",
        ScoreInput,
        score_people,
        frozenset({"write"}),
        "search",
    ),
]
