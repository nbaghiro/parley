"""The eval set (`.docs/testing.md`, The eval set): `make eval`, run by hand before changing a
prompt, the model or an effort level.

The set lives in `api/evals/`:

- `jobs.json`: ten job descriptions, each with what a good brief must contain (words the title
  and location should have, terms the criteria or rubric should mention, whether a salary is
  given).
- `profiles.json`: fifty profiles, five per job, each with the recruiter's judgement (`yes`,
  contact them; `no`; `maybe`) and the reason.
- `replies.json`: twenty candidate replies with the intent and hand-off rule a recruiter would
  give them.

The profiles and replies are invented and anonymised, and the judgements are a stand-in written for
this set, not a recruiter's. So agreement and kappa measure the model against our own guess and
can't yet catch score drift the way `.docs/plan.md` (Risks) relies on. Replace them with a pilot
recruiter's own judgements as they come in, marking each entry `"judged_by": "recruiter"`; the
checks don't change. Until every entry is marked, the summary says how many are stand-ins.

Four checks, each against the real code path:

1. **Brief quality.** Each description goes through `parse_brief` (effort `high`). The brief
   passes when the title and location match, at least two thirds of the expected terms appear
   in the criteria or rubric, the rubric has three to eight weighted lines, the bar is between
   50 and 95, the salary is captured exactly when the description gives one, and the sequence
   starts on day 0.
2. **Scoring agreement.** Each profile is scored against its job's parsed brief with
   `score_one` (effort `medium`). Proposed (fit at or above the bar) is compared with the
   recruiter's yes or no: agreement, Cohen's kappa, the people proposed whom the recruiter
   would skip, and the people missed. `maybe` profiles are reported by fit only.
3. **Draft quality.** For each `yes` profile, the Writer drafts the intro through the same
   `write` the worker runs, in a throwaway database (`parley_eval_test`, rebuilt each run) with
   the email providers faked. Each draft is checked: it exists, the intro is at most 150 words,
   it names the person, it mentions something specific from their profile, it says nothing
   about pay when the brief has no salary, it has no em dash, it asks a question, and an email
   has a subject of at most 70 characters.
4. **Reply classification.** Each reply goes through `classify` (effort `low`) with the
   default hand-off rules: intent accuracy, hand-off accuracy and the confusions.

Usage (from `api/`):

    uv run python -m app.evals                   # every check, against Claude (ANTHROPIC_API_KEY)
    uv run python -m app.evals --llm gemini      # the same set against Gemini (GEMINI_API_KEY)
    uv run python -m app.evals --llm fake        # a dry run with FakeLLM, no API calls
    uv run python -m app.evals --only score,classify --limit 2

`make eval ARGS="--llm gemini"` passes the same arguments, so the providers compare on one set.
Every role runs on the chosen provider (`LLM` is set for the run, and per-role overrides from
`.env` are cleared). A summary is printed and the full
results are written to `api/evals/results/` (not committed).
"""

import argparse
import asyncio
import json
import os
import sys
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Required, TypedDict

from sqlalchemy import make_url, select

from app import scoring
from app.agents.brief import Applied, apply_draft, parse_brief
from app.agents.classify import classify
from app.agents.engine import Usage
from app.agents.runtime import AgentLLM
from app.agents.scorer import score_one
from app.agents.work import write_step
from app.auth import dev_sub
from app.db import dispose_engine, get_sessionmaker
from app.e2e import ensure_database, rebuild_schema
from app.replies import Reading
from app.settings import get_settings
from app.shapes import Brief, Footer, Origin, Profile, Rules, Source, Verdict
from app.status import first_name
from app.tables import Candidate, Message, Search, User
from app.tables import Person as PersonRow

EVALS_DIR = Path(__file__).resolve().parents[1] / "evals"
RESULTS_DIR = EVALS_DIR / "results"
EVAL_DATABASE = "parley_eval_test"
CHECKS = ("brief", "score", "draft", "classify")
CONCURRENCY = 6
INTRO_WORDS = 150
SUBJECT_MAX = 70
EM_DASH = "\u2014"
PAY_WORDS = ("$", "salary", "compensation", " pay ", "per year", "/yr")

# Stand-in names for drafting: the profiles are anonymised ("Candidate P01"), but a draft needs
# a first name to address.
FIRST = ["Priya", "Daniel", "Maya", "Marcus", "Elena", "Omar", "Grace", "Noah", "Aisha", "Leo"]
LAST = [
    "Raman",
    "Reyes",
    "Chen",
    "Okafor",
    "Novak",
    "Haddad",
    "Kim",
    "Tremblay",
    "Diallo",
    "Moretti",
]

Judgement = Literal["yes", "no", "maybe"]


class Expect(TypedDict):
    title_words: list[str]
    location_words: list[str]
    must_terms: list[str]
    salary: bool


@dataclass
class Job:
    id: str
    description: str
    expect: Expect


@dataclass
class Person:
    id: str
    job: str
    name: str
    judgement: Judgement
    note: str
    profile: Profile
    # "stand-in" (written for this set) or "recruiter" (a pilot recruiter's own judgement).
    judged_by: str = "stand-in"


@dataclass
class Reply:
    id: str
    role: str
    reply: str
    intent: str
    handoff: str | None
    judged_by: str = "stand-in"


class BriefJob(TypedDict, total=False):
    passed: Required[bool]
    error: str
    checks: dict[str, bool]
    title: str
    location: str
    salary: str
    line: int
    rubric: list[str]


class BriefResults(TypedDict):
    jobs: dict[str, BriefJob]


class ScoreRow(TypedDict, total=False):
    id: Required[str]
    judgement: Required[Judgement]
    error: str
    job: str
    fit: int | None
    line: int
    proposed: bool
    agrees: bool | None
    note: str


class ScoreResults(TypedDict):
    decided: int
    agreed: int
    kappa: float | None
    proposed_but_no: list[str]
    missed_yes: list[str]
    errors: list[str]
    people: list[ScoreRow]


class DraftRow(TypedDict, total=False):
    id: Required[str]
    checks: Required[dict[str, bool]]
    error: str
    drafted: bool
    job: str
    channel: str
    subject: str | None
    body: str
    passed: bool


class DraftResults(TypedDict):
    drafts: int
    passed: int
    by_check: dict[str, int]
    people: list[DraftRow]


class ReplyExpected(TypedDict):
    intent: str
    handoff: str | None


class ReplyGot(TypedDict):
    intent: str
    handoff: str | None
    summary: str


class ReplyRow(TypedDict, total=False):
    id: Required[str]
    error: str
    reply: str
    expected: ReplyExpected
    got: ReplyGot
    intent_ok: bool
    handoff_ok: bool


class ClassifyResults(TypedDict):
    replies: int
    intent_correct: int
    handoff_correct: int
    confusions: dict[str, int]
    errors: list[str]
    rows: list[ReplyRow]


class Results(TypedDict, total=False):
    brief: BriefResults
    score: ScoreResults
    draft: DraftResults
    classify: ClassifyResults


@dataclass
class EvalSet:
    jobs: list[Job]
    people: list[Person]
    replies: list[Reply]


def load_set(root: Path = EVALS_DIR) -> EvalSet:
    jobs = [Job(**j) for j in json.loads((root / "jobs.json").read_text(encoding="utf-8"))]
    people = [
        Person(**{**p, "profile": Profile.model_validate(p["profile"])})
        for p in json.loads((root / "profiles.json").read_text(encoding="utf-8"))
    ]
    replies = [Reply(**r) for r in json.loads((root / "replies.json").read_text(encoding="utf-8"))]
    return EvalSet(jobs, people, replies)


def stand_in_note(data: EvalSet) -> str | None:
    """A line for the summary while any judgement is a stand-in rather than a recruiter's."""
    people = sum(1 for p in data.people if p.judged_by != "recruiter")
    replies = sum(1 for r in data.replies if r.judged_by != "recruiter")
    if not people and not replies:
        return None
    return (
        f"Note       {people} of {len(data.people)} profile judgements and {replies} of "
        f"{len(data.replies)} reply intents are stand-ins written for this set, not a "
        "recruiter's, so agreement and kappa aren't yet a check on score drift."
    )


def stand_in_name(person_id: str) -> str:
    n = int("".join(ch for ch in person_id if ch.isdigit()) or "0")
    return f"{FIRST[n % len(FIRST)]} {LAST[(n // len(FIRST)) % len(LAST)]}"


async def _gather[T, R](items: list[T], run: Callable[[T], Awaitable[R]]) -> list[R | Exception]:
    gate = asyncio.Semaphore(CONCURRENCY)

    async def one(item: T) -> R | Exception:
        async with gate:
            try:
                return await run(item)
            except Exception as e:
                return e

    return await asyncio.gather(*(one(i) for i in items))


def brief_checks(job: Job, brief: Brief) -> dict[str, bool]:
    expect = job.expect
    role = brief.role.value
    criteria = brief.criteria.value
    title = role.title.lower()
    places = " ".join([role.location, *criteria.locations]).lower()
    terms_text = " ".join(
        [
            *criteria.must,
            *criteria.nice,
            *criteria.titles,
            *[f"{r.line} {r.detail}" for r in brief.rubric.value],
        ]
    ).lower()
    terms = [t.lower() for t in expect["must_terms"]]
    found = sum(1 for t in terms if t in terms_text)
    rubric = brief.rubric.value
    return {
        "title": any(w in title for w in expect["title_words"]),
        "location": any(w in places for w in expect["location_words"]),
        "terms": found * 3 >= len(terms) * 2,
        "rubric": 3 <= len(rubric) <= 8 and sum(r.weight for r in rubric) > 0,
        "bar": 50 <= brief.line.value <= 95,
        "salary": bool(role.salary.strip()) == bool(expect["salary"]),
    }


async def eval_briefs(
    llm: AgentLLM, jobs: list[Job]
) -> tuple[dict[str, BriefJob], dict[str, Brief]]:
    """Returns the per-job results and the parsed briefs by job id."""

    async def parse(job: Job) -> Applied:
        parsed = await parse_brief(llm, job.description)
        return apply_draft(Brief(), parsed.draft, Source(kind="paste", text=job.description))

    answers = await _gather(jobs, parse)
    results: dict[str, BriefJob] = {}
    briefs: dict[str, Brief] = {}
    for job, answer in zip(jobs, answers, strict=True):
        if isinstance(answer, Exception):
            results[job.id] = {"error": f"{type(answer).__name__}: {answer}", "passed": False}
            continue
        briefs[job.id] = answer.brief
        checks = brief_checks(job, answer.brief)
        role = answer.brief.role.value
        results[job.id] = {
            "checks": checks,
            "passed": all(checks.values()),
            "title": role.title,
            "location": role.location,
            "salary": role.salary,
            "line": answer.brief.line.value,
            "rubric": [r.line for r in answer.brief.rubric.value],
        }
    return results, briefs


def kappa(pairs: list[tuple[bool, bool]]) -> float | None:
    """Cohen's kappa for two yes/no raters; None when it's undefined."""
    n = len(pairs)
    if not n:
        return None
    agree = sum(1 for a, b in pairs if a == b) / n
    a_yes = sum(1 for a, _ in pairs if a) / n
    b_yes = sum(1 for _, b in pairs if b) / n
    chance = a_yes * b_yes + (1 - a_yes) * (1 - b_yes)
    if chance >= 1:
        return None
    return round((agree - chance) / (1 - chance), 3)


async def eval_scoring(
    llm: AgentLLM, people: list[Person], briefs: dict[str, Brief]
) -> tuple[ScoreResults, dict[str, list[Verdict]]]:
    """Returns the summary with per-person results, and the verdicts by person id."""
    chosen = [p for p in people if p.job in briefs]

    async def score(p: Person) -> tuple[list[Verdict], Usage]:
        return await score_one(llm, briefs[p.job], p.name, p.profile)

    answers = await _gather(chosen, score)
    rows: list[ScoreRow] = []
    verdicts: dict[str, list[Verdict]] = {}
    pairs: list[tuple[bool, bool]] = []
    for p, answer in zip(chosen, answers, strict=True):
        if isinstance(answer, Exception):
            rows.append({"id": p.id, "judgement": p.judgement, "error": str(answer)})
            continue
        found, _usage = answer
        verdicts[p.id] = found
        brief = briefs[p.job]
        fit = scoring.fit(found, brief.rubric.value)
        proposed = scoring.proposed("new", fit, brief.line.value)
        if p.judgement != "maybe":
            pairs.append((p.judgement == "yes", proposed))
        rows.append(
            {
                "id": p.id,
                "job": p.job,
                "judgement": p.judgement,
                "fit": fit,
                "line": brief.line.value,
                "proposed": proposed,
                "agrees": None if p.judgement == "maybe" else (p.judgement == "yes") == proposed,
                "note": p.note,
            }
        )
    decided = [r for r in rows if r.get("agrees") is not None]
    summary: ScoreResults = {
        "decided": len(decided),
        "agreed": sum(1 for r in decided if r["agrees"]),
        "kappa": kappa(pairs),
        "proposed_but_no": [r["id"] for r in decided if r["judgement"] == "no" and r["proposed"]],
        "missed_yes": [r["id"] for r in decided if r["judgement"] == "yes" and not r["proposed"]],
        "errors": [r["id"] for r in rows if "error" in r],
        "people": rows,
    }
    return summary, verdicts


def draft_checks(
    channel: str, subject: str | None, body: str, first: str, profile: Profile, salary: str
) -> dict[str, bool]:
    text = f"{subject or ''}\n{body}"
    lower = f" {body.lower()} "
    specifics = [profile.company, *profile.skills]
    return {
        "short": len(body.split()) <= INTRO_WORDS,
        "names_them": first.lower() in body.lower(),
        "specific": any(s and s.lower() in body.lower() for s in specifics),
        "no_unsupported_pay": bool(salary.strip()) or not any(w in lower for w in PAY_WORDS),
        "no_em_dash": EM_DASH not in text,
        "asks": "?" in body,
        "subject": channel != "email"
        or (bool((subject or "").strip()) and len(subject or "") <= SUBJECT_MAX),
    }


async def eval_drafts(
    llm: AgentLLM,
    people: list[Person],
    briefs: dict[str, Brief],
    verdicts: dict[str, list[Verdict]],
) -> DraftResults:
    chosen = [p for p in people if p.judgement == "yes" and p.job in briefs]
    maker = get_sessionmaker()
    tag = uuid.uuid4().hex[:8]
    async with maker() as session:
        email = f"eval.{tag}@example.com"
        user = User(
            auth_id=dev_sub(email),
            email=email,
            name="Avery Chen",
            rules=Rules(footer=Footer(name="Avery Chen", address="100 King St W, Toronto ON")),
        )
        session.add(user)
        await session.flush()
        searches: dict[str, uuid.UUID] = {}
        for job_id, brief in briefs.items():
            search = Search(
                user_id=user.id,
                title=brief.role.value.title or job_id,
                brief=brief,
                status="running",
            )
            session.add(search)
            await session.flush()
            searches[job_id] = search.id
        placed: list[tuple[Person, uuid.UUID, str]] = []
        for p in chosen:
            name = stand_in_name(p.id)
            person = PersonRow(
                user_id=user.id,
                name=name,
                linkedin=f"https://www.linkedin.com/in/eval-{tag}-{p.id}",
                profile=p.profile,
                origin=Origin(kind="paste", fetched_at=datetime.now(UTC)),
            )
            session.add(person)
            await session.flush()
            c = Candidate(
                user_id=user.id,
                search_id=searches[p.job],
                person_id=person.id,
                verdicts=verdicts.get(p.id, []),
                stage="approved",
            )
            session.add(c)
            await session.flush()
            placed.append((p, c.id, name))
        await session.commit()

    rows: list[DraftRow] = []
    for p, candidate_id, name in placed:
        try:
            await write_step(candidate_id, llm=llm)
        except Exception as e:
            rows.append({"id": p.id, "error": f"{type(e).__name__}: {e}", "checks": {}})
            continue
        async with maker() as session:
            message = await session.scalar(
                select(Message)
                .where(Message.candidate_id == candidate_id, Message.direction == "out")
                .order_by(Message.created_at.desc())
                .limit(1)
            )
        if message is None:
            rows.append({"id": p.id, "drafted": False, "checks": {"drafted": False}})
            continue
        salary = briefs[p.job].role.value.salary
        checks = {
            "drafted": True,
            **draft_checks(
                message.channel, message.subject, message.body, first_name(name), p.profile, salary
            ),
        }
        rows.append(
            {
                "id": p.id,
                "job": p.job,
                "channel": message.channel,
                "subject": message.subject,
                "body": message.body,
                "checks": checks,
                "passed": all(checks.values()),
            }
        )
    totals: Counter[str] = Counter()
    for r in rows:
        for check, ok in r.get("checks", {}).items():
            totals[check] += int(bool(ok))
    return {
        "drafts": len(rows),
        "passed": sum(1 for r in rows if r.get("passed")),
        "by_check": dict(totals),
        "people": rows,
    }


async def eval_replies(llm: AgentLLM, replies: list[Reply]) -> ClassifyResults:
    rules = Rules().handoff

    async def read(r: Reply) -> tuple[Reading, Usage]:
        return await classify(
            llm,
            role=r.role,
            candidate=stand_in_name(r.id),
            thread=[{"from": "recruiter", "body": f"An intro about the {r.role} role."}],
            reply=r.reply,
            rules=rules,
        )

    answers = await _gather(replies, read)
    rows: list[ReplyRow] = []
    confusions: Counter[str] = Counter()
    for r, answer in zip(replies, answers, strict=True):
        if isinstance(answer, Exception):
            rows.append({"id": r.id, "error": str(answer)})
            continue
        reading, _usage = answer
        intent_ok = reading.intent == r.intent
        handoff_ok = reading.handoff == r.handoff
        if not intent_ok:
            confusions[f"{r.intent} read as {reading.intent}"] += 1
        rows.append(
            {
                "id": r.id,
                "reply": r.reply,
                "expected": {"intent": r.intent, "handoff": r.handoff},
                "got": {
                    "intent": reading.intent,
                    "handoff": reading.handoff,
                    "summary": reading.summary,
                },
                "intent_ok": intent_ok,
                "handoff_ok": handoff_ok,
            }
        )
    return {
        "replies": len(rows),
        "intent_correct": sum(1 for r in rows if r.get("intent_ok")),
        "handoff_correct": sum(1 for r in rows if r.get("handoff_ok")),
        "confusions": dict(confusions),
        "errors": [r["id"] for r in rows if "error" in r],
        "rows": rows,
    }


@dataclass
class Report:
    llm: str
    started_at: str
    results: Results = field(default_factory=Results)
    note: str | None = None

    def summary(self) -> list[str]:
        lines = [f"Parley eval set, {self.llm}, {self.started_at}"]
        brief = self.results.get("brief")
        if brief is not None:
            jobs = brief["jobs"]
            passed = sum(1 for j in jobs.values() if j.get("passed"))
            checks = [ok for j in jobs.values() for ok in j.get("checks", {}).values()]
            lines.append(
                f"Brief      {passed}/{len(jobs)} jobs pass every check; "
                f"{sum(checks)}/{len(checks)} checks pass"
            )
        score = self.results.get("score")
        if score is not None:
            pct = round(score["agreed"] * 100 / score["decided"]) if score["decided"] else 0
            lines.append(
                f"Scoring    {score['agreed']}/{score['decided']} agree on yes or no ({pct}%), "
                f"kappa {score['kappa']}; proposed but no: {len(score['proposed_but_no'])}, "
                f"missed yes: {len(score['missed_yes'])}"
            )
        draft = self.results.get("draft")
        if draft is not None:
            by = ", ".join(f"{k} {v}" for k, v in sorted(draft["by_check"].items()))
            lines.append(f"Drafts     {draft['passed']}/{draft['drafts']} pass every check ({by})")
        replies = self.results.get("classify")
        if replies is not None:
            lines.append(
                f"Replies    intent {replies['intent_correct']}/{replies['replies']}, "
                f"hand-off {replies['handoff_correct']}/{replies['replies']}"
            )
        if self.note:
            lines.append(self.note)
        return lines


async def run(
    llm: AgentLLM,
    *,
    llm_name: str,
    only: tuple[str, ...] = CHECKS,
    limit: int | None = None,
    data: EvalSet | None = None,
) -> Report:
    """Run the chosen checks. `limit` caps the profiles per job and the replies. Drafting needs
    the database the app's settings point at."""
    data = data or load_set()
    people = data.people
    replies = data.replies
    if limit is not None:
        per_job: Counter[str] = Counter()
        kept = []
        for p in people:
            if per_job[p.job] < limit:
                kept.append(p)
                per_job[p.job] += 1
        people = kept
        replies = replies[:limit]
    report = Report(
        llm=llm_name,
        started_at=datetime.now(UTC).isoformat(timespec="seconds"),
        note=stand_in_note(data),
    )
    briefs: dict[str, Brief] = {}
    verdicts: dict[str, list[Verdict]] = {}
    if {"brief", "score", "draft"} & set(only):
        jobs, briefs = await eval_briefs(llm, data.jobs)
        if "brief" in only:
            report.results["brief"] = {"jobs": jobs}
    if {"score", "draft"} & set(only):
        summary, verdicts = await eval_scoring(llm, people, briefs)
        if "score" in only:
            report.results["score"] = summary
    if "draft" in only:
        report.results["draft"] = await eval_drafts(llm, people, briefs, verdicts)
    if "classify" in only:
        report.results["classify"] = await eval_replies(llm, replies)
    return report


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="make eval", description="Run Parley's eval set.")
    parser.add_argument("--llm", choices=("anthropic", "gemini", "fake"), default="anthropic")
    parser.add_argument(
        "--only", default=",".join(CHECKS), help=f"comma-separated: {', '.join(CHECKS)}"
    )
    parser.add_argument("--limit", type=int, default=None, help="profiles per job, and replies")
    parser.add_argument("--out", type=Path, default=None, help="where to write the JSON results")
    args = parser.parse_args(argv)
    chosen = tuple(c.strip() for c in args.only.split(",") if c.strip())
    unknown = [c for c in chosen if c not in CHECKS]
    if unknown:
        parser.error(f"unknown check: {', '.join(unknown)}")
    args.only = chosen
    return args


async def _main(args: argparse.Namespace) -> Report:
    settings = get_settings()
    if "draft" in args.only:
        url = make_url(settings.database_url).set(database=EVAL_DATABASE)
        rendered = url.render_as_string(hide_password=False)
        os.environ["DATABASE_URL"] = rendered
        get_settings.cache_clear()
        await ensure_database(rendered)
        await rebuild_schema(rendered)
    if args.llm == "fake":
        from app.agents.fake import FakeLLM

        llm: AgentLLM = FakeLLM()
    elif args.llm == "gemini":
        from app.agents.gemini import GeminiLLM

        if not settings.gemini_api_key:
            raise SystemExit(
                "Set GEMINI_API_KEY to run the eval set on Gemini, or pass --llm fake."
            )
        llm = GeminiLLM(api_key=settings.gemini_api_key, model=settings.gemini_model)
    else:
        from app.agents.claude import ClaudeLLM

        if not settings.anthropic_api_key:
            raise SystemExit("Set ANTHROPIC_API_KEY to run the eval set, or pass --llm fake.")
        llm = ClaudeLLM(api_key=settings.anthropic_api_key, model=settings.anthropic_model)
    try:
        return await run(llm, llm_name=args.llm, only=args.only, limit=args.limit)
    finally:
        await dispose_engine()


def main(argv: list[str] | None = None) -> None:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    # Drafting finds and verifies addresses: always against the fakes, never a live provider.
    os.environ["FAKE_PROVIDERS"] = "true"
    os.environ["LLM"] = args.llm
    for role in ("CHAT", "SOURCE", "WRITE", "CALLS"):
        os.environ[f"LLM_{role}"] = ""
    get_settings.cache_clear()
    if get_settings().environment == "production":
        raise SystemExit("The eval set doesn't run in production.")
    report = asyncio.run(_main(args))
    out = args.out or RESULTS_DIR / f"{report.started_at.replace(':', '')}-{args.llm}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    results = {**report.results, "note": report.note} if report.note else report.results
    out.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
    sys.stdout.write("\n".join(report.summary()) + f"\nFull results: {out}\n")


if __name__ == "__main__":
    main()
