"""The Sourcer's tools (`.docs/agent-runtime.md` section 4.2): search, add, import, enrich and
score people.

Each tool is a thin wrapper over the domain functions (`app.people`, `app.candidates`,
`app.agents.scorer`, `app.providers.people`), so a person added in chat and one found by a
sourcing round are stored, de-duplicated against the recruiter's people, and scored the same
way. The Planner shares `import_people`.

`search_people` only reads People Data Labs: what it finds waits in the run
(`ctx.inputs.hits`) until `add_candidates` merges the chosen hits into `person` rows and
creates candidates. Every record PDL returns, and every enrichment that matches, is charged to
the search's provider credits. The account's Leave out (companies and email domains in Ground rules)
is applied to every hit as well as the brief's own exclusions, so nobody left out is proposed.

The Sourcer never writes in a thread. What the round found goes back to the activity in
`ctx.inputs.scored`, which decides what to post; a PDL failure is logged, and the model
reads it from the tool's result.
"""

import asyncio
import logging
import uuid
from dataclasses import replace
from functools import partial

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app import addresses, candidates, imports, people, signals
from app.agents import credits, profiles, scorer
from app.agents.engine import JsonObject
from app.agents.runtime import (
    AnyTool,
    Effect,
    LLMError,
    RunContext,
    RunInputs,
    Tool,
    ToolFailed,
)
from app.imports import Imported, emails_in
from app.people import Incoming
from app.providers import storage
from app.providers.people import (
    PeopleProvider,
    PersonHit,
    ProviderError,
    Query,
    SearchPage,
    excluded,
    excluded_domain,
    people_search,
    query_from_brief,
)
from app.refusals import CardNotFound
from app.shapes import FileRef, Profile, dump, effective_rules
from app.tables import Candidate, Person, Search

log = logging.getLogger("parley.agents")

# People one search_people call adds at most, and pages it reads.
SEARCH_LIMIT = 25
MAX_PAGES = 3
# Companies left out that go to the provider with the query. The rest are still dropped here.
PROVIDER_EXCLUDES = 25
ENRICH_ON_IMPORT = 10
# A search PDL turns away for going past its per-minute limit (429) is asked again after the
# wait it gives or, as PDL documents none, once the provider's window (a minute) has passed
# since the first refusal, up to `RATE_RETRIES` times. No single wait is longer than `MAX_WAIT`,
# and a run waits `RATE_BUDGET` seconds at most in all, well inside a round's 15-minute activity
# timeout (`app.workflows.search.ROUND`); past that the refusal goes to the model.
RATE_RETRIES = 2
MAX_WAIT = 65.0
RATE_BUDGET = 150.0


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


async def score(
    ctx: RunContext, search: Search, rows: list[tuple[Candidate, Person]]
) -> scorer.Batch:
    batch = await scorer.score_all(
        ctx.session,
        ctx.user,
        search,
        rows,
        ctx.llm,
        spend=partial(ctx.spend, counts_toward_run=False),
        run_id=ctx.run_id,
    )
    # The model took a while: the line, autonomy and exclusions may have changed meanwhile.
    await ctx.session.flush()
    await ctx.session.refresh(search)
    await ctx.session.refresh(ctx.user)
    scored = ctx.inputs.scored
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
        emails=person.emails,
        linkedin=person.linkedin,
        profile=person.profile,
        kind=person.kind,
        file=file,
        kinds=dict(person.kinds),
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


async def import_people(ctx: RunContext, args: ImportInput) -> JsonObject:
    search = _search(ctx)
    keys = [f.key for f in ctx.inputs.files]
    body = ctx.inputs.body.strip()
    found: list[Incoming] = []
    problems: list[str] = []

    for key in keys:
        stored = await run_in_threadpool(storage.get, ctx.user.id, key)
        if stored is None:
            continue
        ref = FileRef(key=stored.key, name=stored.name)
        label = f'"{stored.name}"'
        is_csv = stored.content_type == "text/csv" or stored.name.lower().endswith(".csv")
        if stored.content_type == "application/pdf" and not is_csv:
            parsed = await _from_profile_text(ctx, stored.text, "pdf", label)
        else:
            as_csv = imports.parse_csv(stored.text)
            if is_csv or as_csv.people:
                parsed = as_csv
            else:
                parsed = await _from_profile_text(ctx, stored.text, "paste", label)
        found.extend(
            incoming(p, ref if p.kind in ("pdf", "export") else None) for p in parsed.people
        )
        problems.extend(f"{stored.name}: {p}" for p in parsed.problems)

    # The message itself is a profile (or a list of profile URLs) when there are no files, or
    # when it clearly holds one; otherwise it's the recruiter's note about the files.
    if body and (not keys or _looks_like_profile(body)):
        parsed = await _from_profile_text(ctx, body, "paste", "the message")
        found.extend(incoming(p) for p in parsed.people)
        problems.extend(parsed.problems)

    if not found:
        raise ToolFailed(
            " ".join(problems)
            or "The latest message has no profile, LinkedIn URL, profile PDF or CSV to import."
        )

    # A paste of bare profile URLs has nothing to score yet: fill those in first when people
    # search is on, before matching, so someone already pasted without their URL is found again
    # rather than added twice. Each fill-in costs a credit, so it stops when the search has none
    # left; those people are still added, by the name in their URL.
    enriched = 0
    tried: set[str] = set()
    provider = people_search(ctx.user)
    first = [i for i in found if i.linkedin and not i.profile.title][:ENRICH_ON_IMPORT]
    out_of_credits = False
    if provider is not None:
        for item in first:
            if not await credits.has_left(ctx):
                out_of_credits = True
                break
            ctx.status(f"Filling in {item.name}'s profile")
            tried.add(item.linkedin or "")
            if await _enrich_incoming(ctx, item, provider):
                enriched += 1

    ctx.status(f"Adding {_people(len(found))}")
    result = await people.add_to_search(
        ctx.session, search, found, actor="parley", run_id=ctx.run_id
    )
    added = [(c, await _person(ctx, c)) for c in result.candidates]
    already = result.already

    # Matched people still thin, and URLs past the first batch. One lookup per URL: a profile
    # PDL filled in without a title isn't looked up, and charged, again.
    bare = [p for _, p in added if p.linkedin and p.linkedin not in tried and not p.profile.title]
    bare = bare[:ENRICH_ON_IMPORT]
    short = len(bare) if out_of_credits else 0
    if provider is not None and not out_of_credits:
        for n, p in enumerate(bare):
            if not await credits.has_left(ctx):
                short = len(bare) - n
                break
            ctx.status(f"Filling in {p.name}'s profile")
            if await _enrich(ctx, p, provider):
                enriched += 1
    if short:
        await credits.ran_out(ctx)
        waits = f"{_people(short)} {'is' if short == 1 else 'are'} added without a profile"
        problems.insert(
            0,
            (
                f"This search ran out of provider credits after filling in {_people(enriched)}, "
                f"so {waits}."
                if enriched
                else f"This search has no provider credits left, so {waits}."
            )
            + " I've asked whether to raise the allowance, and I can fill them in once it's "
            "raised.",
        )

    if added:
        ctx.status(f"Scoring {_people(len(added[: scorer.BATCH]))}")
    batch = await score(ctx, search, added) if added else scorer.Batch([])
    waiting = max(0, len(added) - len(batch.results))
    if waiting and search.status == "running":
        # The search's workflow scores the rest in a round of its own, which doesn't search.
        signals.queue(ctx.session, signals.search_workflow(search.id), "find_more")
    view = _score_view(batch)
    return {
        "search_id": str(search.id),
        "added": len(added),
        "already_in_search": already,
        "enriched": enriched,
        "waiting_for_credits": short,
        "not_scored_yet": waiting + len(view["failed"]),
        "proposed": sum(1 for s in view["scored"] if s["proposed"]),
        "line": search.brief.line.value,
        "problems": problems[:20],
        "candidate_ids": [str(c.id) for c, _ in added],
        **view,
    }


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
    return Incoming(
        name=hit.name,
        emails=hit.emails,
        linkedin=hit.linkedin,
        profile=_profile(hit),
        kind="pdl",
        provider_id=hit.provider_id,
        kinds=dict(hit.kinds),
    )


def _provider_failed(ctx: RunContext, error: ProviderError) -> None:
    """People Data Labs failed. A refused key, or an account out of credits, is Parley's to fix,
    so it's logged as an error (and reaches Sentry); a rate limit that outlasted the retries is
    only noted; an outage is a warning. Whatever it was, the next round tries again."""
    extra = {"run_id": str(ctx.run_id), "status": error.status}
    if error.rejected:
        log.error("People Data Labs refused Parley's key: %s", error, extra=extra)
    elif error.out_of_credits:
        log.error("People Data Labs has no credits left on Parley's key: %s", error, extra=extra)
    elif error.rate_limited:
        log.info("People Data Labs is rate limiting Parley: %s", error, extra=extra)
    else:
        log.warning("People Data Labs failed: %s", error, extra=extra)


async def search_page(
    provider: PeopleProvider, query: Query, *, limit: int, cursor: str | None, inputs: RunInputs
) -> SearchPage:
    attempt = 0
    loop = asyncio.get_running_loop()
    window_opened: float | None = None
    while True:
        try:
            return await provider.search(query, limit=limit, cursor=cursor)
        except ProviderError as e:
            if not e.rate_limited or attempt >= RATE_RETRIES:
                raise
            attempt += 1
            now = loop.time()
            if window_opened is None or now - window_opened >= provider.rate_window:
                window_opened = now
            # Without a wait from the provider, the rest of the window, and a little over.
            wait = e.retry_after
            if wait is None:
                wait = window_opened + provider.rate_window - now + 1.0
            wait = min(max(wait, 0.0), MAX_WAIT)
            if inputs.rate_waited + wait > RATE_BUDGET:
                raise
            inputs.rate_waited += wait
            await asyncio.sleep(wait)


def _hit_view(hit_id: str, hit: PersonHit) -> JsonObject:
    return {
        "hit_id": hit_id,
        "name": hit.name,
        "title": hit.title,
        "company": hit.company,
        "location": hit.location,
        "years": hit.years,
        "skills": hit.skills[:8],
        "has_email": bool(hit.emails),
        "has_linkedin": bool(hit.linkedin),
    }


async def search_people(ctx: RunContext, args: SearchInput) -> JsonObject:
    search = _search(ctx)
    if ctx.inputs.searched_before:
        # A retried round whose earlier attempt already paid for its search.
        raise ToolFailed(
            "This round has already searched People Data Labs. Score the people listed in the "
            "trigger instead."
        )
    left = await credits.remaining(ctx)
    if left is not None:
        left -= credits.reserve(left)
    limit = max(1, min(SEARCH_LIMIT, args.limit, left if left is not None else SEARCH_LIMIT))
    provider = people_search(ctx.user)
    if provider is None:
        raise ToolFailed(
            "People search isn't available. The recruiter can add people from LinkedIn in this "
            "conversation."
        )
    query = query_from_brief(search.brief)
    if not query.titles and not query.keywords:
        raise ToolFailed("The brief has no job titles or must-haves to search for.")
    # Ground rules' Leave out holds for every search: its companies join the brief's, and its
    # email domains are checked on each hit, so no one left out is ever proposed.
    leave_out = effective_rules(ctx.user.rules, search.rules).exclude
    companies = list(dict.fromkeys([*query.exclude, *leave_out.companies]))
    query = replace(query, exclude=companies[:PROVIDER_EXCLUDES])

    members = (
        await ctx.session.execute(
            select(Candidate.person_id, Person.origin["provider_id"].astext)
            .join(Person, Person.id == Candidate.person_id)
            .where(Candidate.search_id == search.id)
            .order_by(Candidate.created_at, Candidate.id)
        )
    ).all()
    in_search = {person_id for person_id, _ in members}
    hits = ctx.inputs.hits
    # PDL charges for every record it returns, so the people the search already has (and those
    # this run has found) are left out of the query rather than bought again and dropped.
    known_ids = [pid for _, pid in members if pid]
    known_ids += [h.provider_id for h in hits.values() if h.provider_id]
    query = replace(query, skip_ids=known_ids)
    seen: set[str] = {m for h in hits.values() for m in (h.linkedin, *h.emails, h.provider_id) if m}
    fresh: list[tuple[str, PersonHit]] = []
    errors: list[str] = []
    searched: list[str] = []
    ctx.status(f"Searching {provider.name}")
    cursor: str | None = None
    # Every record a page returns is charged, kept or not, so the pages stop at what's left.
    charged = 0
    try:
        for _ in range(MAX_PAGES):
            size = limit if left is None else min(limit, left - charged)
            if size <= 0:
                break
            page = await search_page(provider, query, limit=size, cursor=cursor, inputs=ctx.inputs)
            ctx.charge(len(page.hits))
            charged += len(page.hits)
            # Kept on a sourcing round's ledger row, so a retry of the round doesn't pay again.
            ctx.inputs.searched = True
            ctx.inputs.no_match = cursor is None and not page.hits
            for hit in page.hits:
                marks = {m for m in (hit.linkedin, *hit.emails, hit.provider_id) if m}
                if (
                    not hit.name
                    # The providers are asked to leave these out; this holds when one
                    # doesn't (a renamed company, a provider that ignores the filter).
                    or excluded(hit, companies)
                    or excluded_domain(hit, leave_out.domains)
                    or marks & seen
                ):
                    continue
                seen |= marks
                known = await people.find(
                    ctx.session,
                    ctx.user.id,
                    emails=hit.emails,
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
        _provider_failed(ctx, e)
        ctx.inputs.pdl_out_of_credits = e.out_of_credits

    # A failed provider isn't a failed tool: what was found before it failed stays, and the
    # model reads the error from the result.
    return {
        "found": [_hit_view(hit_id, hit) for hit_id, hit in fresh],
        "searched": searched,
        "errors": errors,
    }


async def add_candidates(ctx: RunContext, args: AddInput) -> JsonObject:
    search = _search(ctx)
    hits = ctx.inputs.hits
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
                "title": p.profile.title,
                "company": p.profile.company,
                "thin": not p.profile.title and not p.profile.career,
            }
            for c, p in added
        ],
        "already_in_search": result.already,
    }


async def _enrich_incoming(ctx: RunContext, item: Incoming, provider: PeopleProvider) -> bool:
    """Fill in a pasted profile URL from People Data Labs."""
    try:
        hit = await provider.enrich(
            linkedin=item.linkedin,
            email=next(iter(item.emails), None),
            name=None,
            company=None,
            provider_id=None,
        )
    except ProviderError as e:
        _provider_failed(ctx, e)
        return False
    if hit is None:
        return False
    ctx.charge(1)
    item.profile = people.merge_profile(item.profile, _profile(hit))
    item.emails = emails_in([*item.emails, *hit.emails])
    item.kinds = {**item.kinds, **hit.kinds}
    if hit.name and imports.name_from_slug(item.linkedin or "") == item.name:
        item.name = hit.name
    return True


async def _enrich(ctx: RunContext, p: Person, provider: PeopleProvider) -> bool:
    profile = p.profile
    try:
        hit = await provider.enrich(
            linkedin=p.linkedin,
            email=next(iter(addresses.emails_of(p)), None),
            name=p.name if profile.company else None,
            company=profile.company or None,
            provider_id=p.origin.provider_id if p.origin.kind == "pdl" else None,
        )
    except ProviderError as e:
        _provider_failed(ctx, e)
        return False
    if hit is None:
        return False
    ctx.charge(1)
    p.profile = people.merge_profile(profile, _profile(hit))
    for email in hit.emails:
        await addresses.add(ctx.session, p, email, source="pdl", kind=hit.kinds.get(email))
    if hit.name and not profile.title and imports.name_from_slug(p.linkedin or "") == p.name:
        p.name = hit.name
    await ctx.session.flush()
    return True


async def enrich_profile(ctx: RunContext, args: EnrichInput) -> JsonObject:
    search = _search(ctx)
    try:
        [(c, p)] = await candidates.in_search(ctx.session, search, [uuid.UUID(args.candidate_id)])
    except (ValueError, CardNotFound):
        raise ToolFailed(f"{args.candidate_id} isn't a candidate in this search.") from None
    provider = people_search(ctx.user)
    if provider is None:
        raise ToolFailed("People search isn't available, so there's nothing to enrich from.")
    ctx.status(f"Filling in {p.name}'s profile")
    if not await _enrich(ctx, p, provider):
        raise ToolFailed(f"People Data Labs had nothing more on {p.name}.")
    return {
        "id": str(c.id),
        "name": p.name,
        "profile": dump(p.profile),
        "emails": addresses.emails_of(p),
    }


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
    brief = search.brief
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
    "the search are skipped.",
    ImportInput,
    import_people,
    # Not `spend`: a file or a paste always imports, and each fill-in checks the credits left.
    frozenset({"write", "signal", "external"}),
    "search",
)

TOOLS: list[AnyTool] = [
    IMPORT,
    Tool(
        "search_people",
        "Search People Data Labs with the brief's titles, locations and must-haves. Returns "
        "people not in the search yet, each with a hit id for add_candidates. Every record "
        "returned uses a provider credit.",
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
        "Fill in a candidate's thin profile (title, career, skills, email) from People "
        "Data Labs, by their LinkedIn URL or email. Uses a provider credit when it matches.",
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
