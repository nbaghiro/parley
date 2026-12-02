"""The context Parley sees in a chat turn (`.docs/agent-runtime.md` section 3.2).

Every turn is built in the same order, so the stable parts stay cached between turns:

1. the system prompt: Parley's base prompt and the Planner's role prompt;
2. the tools, sorted (sent by the adapter; Claude renders them before the system prompt);
3. the recruiter: name, account rules and connections;
4. the thread's subject: for a search, its brief, rules, pipeline, next steps, open decisions and
   the activity since Parley's last turn; for Today, every open search's status line, every open
   decision in summary and the activity since the last turn;
5. the conversation: the turns after the latest summary, oldest first. Parley's cards are short
   text references (`[people card: proposed people in Staff ML Engineer]`) and updates are
   marked as automated events (`[update, 03:12] ...`).

Parts 1 and 2 never change within a thread; 3 and 4 change only when the data does. The system
blocks carry two cache breakpoints for Claude: after the role prompt (which, with the tools in
front of it, closes parts 1 and 2) and after the subject. Gemini caches the same prefix
implicitly.

`fold` keeps the conversation short: once its turns pass `settings.fold_tokens` (estimated at
four characters a token) or number more than `THREAD_LIMIT`, the oldest are summarised into a
`summary` turn, dated at the last turn it covers, and only the turns after it are sent from then
on. Every turn after the latest summary is read, so none drops out of the context unfolded.
"""

import json
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import activity, decisions, turns
from app.activity import RUN_FINISHED
from app.agents.roles import PLANNER, Role
from app.agents.runtime import AgentLLM, AssistantTurn, Msg, SystemBlock, Usage, UserText
from app.agents.summarise import summarise
from app.providers import storage
from app.settings import get_settings
from app.shapes import SEARCH_RULE_KEYS, Brief, Rules, dump, effective_rules
from app.tables import (
    Activity,
    Candidate,
    Connection,
    Decision,
    Message,
    Person,
    Search,
    Turn,
    User,
)

THREAD_LIMIT = 60
ACTIVITY_SHOWN = 25
DECISIONS_SHOWN = 15
NEXT_SHOWN = 5
CSV_PREVIEW_LINES = 6
# When the thread has no Parley turn yet, the activity shown goes back this far.
FIRST_LOOK = timedelta(days=1)


@dataclass
class Context:
    system: list[SystemBlock]
    history: list[Msg]
    # Tokens the fold's summary call used, for the caller to count against the run.
    usage: list[Usage] = field(default_factory=list)


# --- part 3: the recruiter -------------------------------------------------------------------


async def recruiter_block(session: AsyncSession, user: User, now: datetime) -> str:
    rules = Rules.model_validate(user.rules)
    local = now.astimezone(ZoneInfo(rules.quiet_hours.tz))
    connections = (
        await session.scalars(
            select(Connection).where(Connection.user_id == user.id).order_by(Connection.provider)
        )
    ).all()
    linked = [
        {"provider": c.provider, "handle": c.handle, "status": c.status, "failure": c.failure}
        for c in connections
    ]
    account = dump(rules)
    account.pop("footer", None)
    return "\n".join(
        [
            "# The recruiter",
            f"Name: {user.name}",
            f"Now: {local.strftime('%A %d %B %Y, %H:%M')} ({rules.quiet_hours.tz})",
            "Everything paused: " + ("yes" if user.paused_at is not None else "no"),
            "Default rules: " + json.dumps(account, sort_keys=True),
            "Connections: " + (json.dumps(linked, sort_keys=True) if linked else "none"),
        ]
    )


# --- part 4: the subject ---------------------------------------------------------------------


async def last_parley_at(
    session: AsyncSession, user_id: uuid.UUID, search_id: uuid.UUID | None, exclude: set[uuid.UUID]
) -> datetime | None:
    query = select(Turn.created_at).where(
        *turns.in_thread(user_id, search_id), Turn.speaker == "parley", turns.visible()
    )
    if exclude:
        query = query.where(Turn.id.not_in(exclude))
    return await session.scalar(query.order_by(Turn.created_at.desc()).limit(1))


async def activity_since(
    session: AsyncSession, user: User, search_id: uuid.UUID | None, since: datetime
) -> list[str]:
    query = select(Activity).where(
        Activity.user_id == user.id,
        Activity.created_at > since,
        Activity.verb != RUN_FINISHED,
    )
    if search_id is not None:
        query = query.where(Activity.search_id == search_id)
    rows = (
        await session.scalars(query.order_by(Activity.created_at.desc()).limit(ACTIVITY_SHOWN))
    ).all()
    texts = await activity.describe(session, rows)
    tz = Rules.model_validate(user.rules).quiet_hours.tz
    return [
        f"{_clock(r.created_at, tz)} {'you' if r.actor == 'you' else 'Parley'}: {texts[r.id]}"
        for r in reversed(rows)
        if texts.get(r.id)
    ]


def _clock(at: datetime, tz: str, now: datetime | None = None) -> str:
    local = at.astimezone(ZoneInfo(tz))
    today = (now or datetime.now(UTC)).astimezone(ZoneInfo(tz)).date()
    return local.strftime("%H:%M") if local.date() == today else local.strftime("%b %d %H:%M")


async def pipeline(session: AsyncSession, search: Search) -> dict[str, dict[str, int]]:
    """People by stage, with how many of them reach the fit line."""
    line = Brief.model_validate(search.brief).line.value
    rows = (
        await session.execute(
            select(Candidate.stage, Candidate.fit).where(Candidate.search_id == search.id)
        )
    ).all()
    out: dict[str, dict[str, int]] = {}
    for stage, fit in rows:
        entry = out.setdefault(stage, {"people": 0, "at_or_above_line": 0, "not_scored": 0})
        entry["people"] += 1
        if fit is None:
            entry["not_scored"] += 1
        elif fit >= line:
            entry["at_or_above_line"] += 1
    return out


async def next_due(session: AsyncSession, search: Search) -> list[str]:
    rows = (
        await session.execute(
            select(Person.name, Candidate.next_step)
            .join(Person, Person.id == Candidate.person_id)
            .where(Candidate.search_id == search.id, Candidate.next_step.is_not(None))
        )
    ).all()
    steps = [
        (
            str(step.get("at") or "~"),
            f"{name}: {step.get('kind')} {step.get('label') or ''}".strip(),
        )
        for name, step in rows
        if step and step.get("kind") not in (None, "none")
    ]
    steps.sort()
    return [f"{text}{'' if at == '~' else f' at {at}'}" for at, text in steps[:NEXT_SHOWN]]


async def open_decisions(
    session: AsyncSession, user: User, search_id: uuid.UUID | None
) -> list[str]:
    found = await decisions.needs(session, user.id, search_id=search_id)
    ids = [i.decision_id for i in found.items() if i.decision_id is not None]
    rows = (
        (
            await session.execute(
                select(Decision, Person.name)
                .outerjoin(Candidate, Candidate.id == Decision.candidate_id)
                .outerjoin(Person, Person.id == Candidate.person_id)
                .where(Decision.id.in_(ids))
            )
        ).all()
        if ids
        else []
    )
    by_id = {d.id: (d, name) for d, name in rows}
    lines: list[str] = []
    for item in found.items():
        if item.decision_id is None:
            lines.append(f"connection {item.ref} stopped working")
            continue
        d, name = by_id[item.decision_id]
        payload = d.payload or {}
        detail = payload.get("why") or payload.get("summary") or payload.get("guard") or ""
        where = "" if search_id is not None else f" in {item.search_title}"
        who = f" {name}" if name else ""
        lines.append(f"{d.kind}{who}{where} (decision {d.id}){': ' + detail if detail else ''}")
    if len(lines) > DECISIONS_SHOWN:
        counts = Counter(line.split(" ", 1)[0] for line in lines)
        more = len(lines) - DECISIONS_SHOWN
        summary = ", ".join(f"{n} {kind}" for kind, n in sorted(counts.items()))
        lines = [*lines[:DECISIONS_SHOWN], f"and {more} more ({summary} in all)"]
    return lines


async def status_line(session: AsyncSession, search: Search) -> str:
    stages = await pipeline(session, search)
    counts = ", ".join(f"{v['people']} {k}" for k, v in sorted(stages.items())) or "nobody yet"
    return f'"{search.title}" (id {search.id}): {search.status}; {counts}'


async def subject_block(
    session: AsyncSession, user: User, search: Search | None, since: datetime
) -> str:
    lines: list[str]
    if search is not None:
        brief = Brief.model_validate(search.brief)
        view = dump(brief)
        view["source"] = {"kind": brief.source.value.kind}
        rules = dump(effective_rules(user.rules, search.rules))
        lines = [
            "# This thread",
            f'The search "{search.title}" (id {search.id}), status {search.status}.',
            "Brief: " + json.dumps(view, sort_keys=True),
            "Effective rules: "
            + json.dumps({k: v for k, v in rules.items() if k in SEARCH_RULE_KEYS}, sort_keys=True),
            "Pipeline by stage: " + json.dumps(await pipeline(session, search), sort_keys=True),
            "Next steps due soonest: " + json.dumps(await next_due(session, search)),
        ]
        scope: uuid.UUID | None = search.id
    else:
        open_searches = (
            await session.scalars(
                select(Search)
                .where(Search.user_id == user.id, Search.status != "closed")
                .order_by(Search.created_at)
            )
        ).all()
        lines = [
            "# This thread",
            "The Today conversation, across every search. Name a search by its id when you act "
            "on it.",
            "Open searches:",
            *[f"- {await status_line(session, s)}" for s in open_searches],
        ]
        if not open_searches:
            lines.append("- none yet")
        scope = None
    waiting = await open_decisions(session, user, scope)
    lines.append("Open decisions:")
    lines.extend(f"- {w}" for w in waiting) if waiting else lines.append("- none")
    happened = await activity_since(session, user, scope, since)
    lines.append("Since your last turn here:")
    lines.extend(f"- {h}" for h in happened) if happened else lines.append("- nothing new")
    return "\n".join(lines)


# --- part 5: the conversation ----------------------------------------------------------------


class CardLabels:
    """Short text references for cards, looked up once per build."""

    def __init__(self, session: AsyncSession, user_id: uuid.UUID) -> None:
        self.session = session
        self.user_id = user_id
        self.seen: dict[str, str] = {}

    async def _search_title(self, raw: str) -> str:
        title = await self.session.scalar(
            select(Search.title).where(Search.id == uuid.UUID(raw), Search.user_id == self.user_id)
        )
        return title or "a search"

    async def _name_of_candidate(self, raw: str) -> str:
        name = await self.session.scalar(
            select(Person.name)
            .join(Candidate, Candidate.person_id == Person.id)
            .where(Candidate.id == uuid.UUID(raw), Candidate.user_id == self.user_id)
        )
        return name or "someone"

    async def _name_of_message(self, raw: str) -> str:
        name = await self.session.scalar(
            select(Person.name)
            .join(Candidate, Candidate.person_id == Person.id)
            .join(Message, Message.candidate_id == Candidate.id)
            .where(Message.id == uuid.UUID(raw), Message.user_id == self.user_id)
        )
        return name or "someone"

    async def label(self, card_type: str, ref: str) -> str:
        key = f"{card_type}:{ref}"
        if key in self.seen:
            return self.seen[key]
        kind, _, raw = ref.partition(":")
        rest = raw.split(":")
        try:
            text = await self._label(card_type, kind, rest)
        except ValueError:
            text = card_type
        self.seen[key] = f"[{card_type} card: {text}]" if text != card_type else f"[{text} card]"
        return self.seen[key]

    async def _label(self, card_type: str, kind: str, rest: list[str]) -> str:
        if card_type == "plan" and kind == "search":
            return f"the plan for {await self._search_title(rest[0])}"
        if card_type == "people" and kind == "search":
            which = rest[1] if len(rest) > 1 else "proposed"
            return f"{which} people in {await self._search_title(rest[0])}"
        if card_type == "person" and kind == "candidate":
            return await self._name_of_candidate(rest[0])
        if card_type == "draft" and kind == "message":
            return f"draft to {await self._name_of_message(rest[0])}"
        if card_type == "reply" and kind == "message":
            return f"{await self._name_of_message(rest[0])}'s reply and the answer"
        if card_type == "proposal" and kind == "decision":
            d = await self.session.get(Decision, uuid.UUID(rest[0]))
            why = str((d.payload or {}).get("why") or "") if d is not None else ""
            return f"suggestion: {why}" if why else "a suggestion"
        if card_type == "stats" and kind == "search":
            return f"numbers for {await self._search_title(rest[0])}"
        if card_type == "stats":
            return "numbers across every search"
        if card_type == "needs":
            return "what's waiting on you"
        if card_type == "connection":
            return kind
        if card_type == "file":
            return ":".join(rest[-1:]) or "a file"
        return card_type


def attachments(user_id: uuid.UUID, turn: Turn) -> list[storage.StoredFile]:
    found = []
    for item in turn.attachments:
        stored = storage.get(user_id, str(item.get("key", "")))
        if stored is not None:
            found.append(stored)
    return found


def _csv_preview(f: storage.StoredFile) -> str:
    """A CSV is shown by its first lines and size, not whole: an export of a few hundred people
    would fill the model's context. `import_people` reads the whole file from storage."""
    lines = f.text.splitlines()
    rows = max(0, len([ln for ln in lines if ln.strip()]) - 1)
    head = "\n".join(lines[:CSV_PREVIEW_LINES])
    return f'Attached file "{f.name}" (a CSV export, about {rows} rows). Its first lines:\n{head}'


def recruiter_text(user_id: uuid.UUID, turn: Turn, *, with_files: bool) -> str:
    parts = [turn.body.strip()] if turn.body.strip() else []
    for f in attachments(user_id, turn):
        pages = f" ({f.pages} pages)" if f.pages and f.pages > 1 else ""
        if with_files and f.content_type == "text/csv":
            parts.append(_csv_preview(f))
        elif with_files:
            parts.append(f'Attached file "{f.name}"{pages}:\n{f.text}')
        else:
            parts.append(f'[Attached file "{f.name}"]')
    return "\n\n".join(parts)


SUMMARY_LEAD = "[Summary of this conversation before the turns below]"


async def render(session: AsyncSession, user: User, rows: list[Turn], now: datetime) -> list[Msg]:
    """Turns as the model sees them: the recruiter as user text, Parley as assistant text with
    card references, updates as marked automated events. History starts on a user message."""
    labels = CardLabels(session, user.id)
    tz = Rules.model_validate(user.rules).quiet_hours.tz
    out: list[Msg] = []
    for t in rows:
        cards = " ".join([await labels.label(c.get("type", ""), c.get("ref", "")) for c in t.cards])
        if t.kind == "summary":
            out.append(UserText(f"{SUMMARY_LEAD}\n{t.body}"))
        elif t.speaker == "you":
            out.append(UserText(recruiter_text(user.id, t, with_files=False)))
        elif t.kind == "update":
            body = " ".join(p for p in (t.body.strip(), cards) if p)
            out.append(UserText(f"[update, {_clock(t.created_at, tz, now)}] {body}"))
        else:
            text = "\n\n".join(p for p in (t.body.strip(), cards) if p)
            if text:
                out.append(AssistantTurn(text))
    while out and not isinstance(out[0], UserText):
        out.pop(0)
    return out


def estimate(rows: list[Turn]) -> int:
    return sum(len(t.body) + 40 * len(t.cards) for t in rows) // 4


def transcript(rows: list[Turn]) -> str:
    lines = []
    for t in rows:
        who = (
            "Recruiter"
            if t.speaker == "you"
            else "[update] Parley"
            if t.kind == "update"
            else "Parley"
        )
        cards = ", ".join(f"{c.get('type')} card" for c in t.cards)
        lines.append(f"{who}: {t.body.strip()}" + (f" (showed {cards})" if cards else ""))
    return "\n".join(lines)


async def fold(
    session: AsyncSession,
    user: User,
    search_id: uuid.UUID | None,
    llm: AgentLLM,
    rows: list[Turn],
) -> tuple[list[Turn], Usage | None]:
    """When the turns after the latest summary pass the threshold, fold all but the newest
    `fold_keep` into a new summary turn. Returns the rows to send and the call's usage."""
    settings = get_settings()
    summary = rows[0] if rows and rows[0].kind == "summary" else None
    rest = rows[1:] if summary is not None else rows
    small = estimate(rest) <= settings.fold_tokens and len(rest) <= THREAD_LIMIT
    if small or len(rest) <= settings.fold_keep:
        return rows, None
    old, keep = rest[: -settings.fold_keep], rest[-settings.fold_keep :]
    text, usage = await summarise(
        llm, previous=summary.body if summary else "", transcript=transcript(old)
    )
    folded = await turns.write_turn(
        session,
        user_id=user.id,
        search_id=search_id,
        speaker="parley",
        kind="summary",
        body=text,
        at=old[-1].created_at,
    )
    return [folded, *keep], usage


# --- the whole context -----------------------------------------------------------------------


async def build(
    session: AsyncSession,
    user: User,
    search: Search | None,
    llm: AgentLLM,
    *,
    exclude: tuple[uuid.UUID, ...] = (),
    role: Role = PLANNER,
    now: datetime | None = None,
    fold_history: bool = True,
) -> Context:
    """Everything but the newest recruiter message, which the caller appends with its files."""
    when = now or datetime.now(UTC)
    search_id = search.id if search is not None else None
    since = await last_parley_at(session, user.id, search_id, set(exclude)) or (when - FIRST_LOOK)
    system = [
        SystemBlock(role.system, cache=True),
        SystemBlock(await recruiter_block(session, user, when)),
        SystemBlock(await subject_block(session, user, search, since), cache=True),
    ]
    rows = [
        t
        for t in await turns.recent(
            session, user.id, search_id, None if fold_history else THREAD_LIMIT
        )
        if t.id not in exclude
    ]
    usage: list[Usage] = []
    if fold_history:
        rows, spent = await fold(session, user, search_id, llm, rows)
        if spent is not None:
            usage.append(spent)
    return Context(system=system, history=await render(session, user, rows, when), usage=usage)
