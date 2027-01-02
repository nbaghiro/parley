"""Activity (`.docs/data-model.md` section 2.9): what happened, in a form a person reads.

`record(...)` adds one row in the caller's transaction, so it lands or disappears with the change
it describes. Rows are things the Activity screen shows ("Sent the intro to Priya", "Skipped 4
agency profiles"); an agent's individual steps don't go here. An agent run ends with one
`run.finished` row carrying its tokens and provider credits in `data`, and budgets are sums over
those rows.

Conventions:

- `actor` is `you` (the recruiter), `parley` (an agent or a workflow acting for them) or
  `system` (the mailbox, an unsubscribe link, retention).
- `verb` is `noun.past_tense`: `message.sent`, `candidate.skipped`, `brief.changed`.
- `search_id` and `candidate_id` place the row, so a search's and a person's activity are one
  indexed query each.

`describe(...)` turns rows into the recruiter's words for the Activity screen and Ground rules'
recent decisions.
"""

import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from datetime import time as clock
from zoneinfo import ZoneInfo

from pydantic import JsonValue
from sqlalchemy import Integer, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.status import join_words
from app.tables import Activity, Actor, Candidate, Json, Person, Search

RUN_FINISHED = "run.finished"
# The Guard's check of a message, which spends tokens outside any agent run.
GUARDED = "message.guarded"

# What Ground rules lists under "Recent decisions": what the recruiter or Parley decided.
DECISION_VERBS = (
    "candidate.approved",
    "candidate.skipped",
    "candidate.new",
    "candidate.declined",
    "candidate.bounced",
    "candidate.handed_off",
    "candidate.restarted",
    "message.approved",
    "message.discarded",
    "message.sent",
    "message.failed",
    "search.started",
    "search.paused",
    "search.resumed",
    "search.closed",
    "brief.changed",
    "rules.changed",
    "person.do_not_contact",
    "person.contactable",
    "connection.connected",
    "connection.removed",
    "reply.taken_over",
    "handoff.handled",
    "proposal.accepted",
    "proposal.dismissed",
)

PROVIDERS = {
    "gmail": "Gmail",
    "linkedin": "LinkedIn",
    "calendar": "your calendar",
    "pdl": "People Data Labs",
    "findymail": "Findymail",
    "millionverifier": "MillionVerifier",
}

RULE_FIELDS = {
    "autonomy": "autonomy level",
    "target": "pipeline target",
    "sequence": "sequence",
    "answers": "replies Parley answers",
    "handoff": "hand-off triggers",
    "daily_limit": "daily limit",
    "quiet_hours": "quiet hours",
    "exclude": "exclusions",
    "footer": "email footer",
    "brief_at": "morning brief time",
    "credits": "provider credit allowance",
}

SECTIONS = {
    "line": "fit line",
    "role": "role",
    "rubric": "rubric",
    "criteria": "criteria",
    "objective": "objective",
    "guidance": "standing guidance",
}

DNC_WORDS = {
    "opted_out": "asked not to be contacted again",
    "bounced": "has an address that bounced",
    "complained": "reported an email as spam",
    "by_you": "is on your never-contact list",
}


async def record(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    actor: Actor,
    verb: str,
    search_id: uuid.UUID | None = None,
    candidate_id: uuid.UUID | None = None,
    data: Mapping[str, JsonValue] | None = None,
    run_id: uuid.UUID | None = None,
) -> Activity:
    row = Activity(
        user_id=user_id,
        actor=actor,
        verb=verb,
        search_id=search_id,
        candidate_id=candidate_id,
        data=dict(data or {}),
        run_id=run_id,
    )
    session.add(row)
    await session.flush()
    return row


def day_start(tz: str, now: datetime | None = None) -> datetime:
    """Midnight today in `tz`, as an aware datetime."""
    zone = ZoneInfo(tz)
    local = (now or datetime.now(UTC)).astimezone(zone)
    return datetime.combine(local.date(), clock(0), tzinfo=zone)


async def tokens_today(
    session: AsyncSession,
    user_id: uuid.UUID,
    tz: str,
    *,
    search_id: uuid.UUID | None = None,
    today_thread: bool = False,
    now: datetime | None = None,
) -> int:
    """Tokens spent today (recruiter's time zone), summed from `run.finished` rows and the
    Guard's `message.guarded` rows: on one search, on the Today conversation, or across the
    account."""
    query = select(func.coalesce(func.sum(Activity.data["tokens"].astext.cast(Integer)), 0)).where(
        Activity.user_id == user_id,
        Activity.verb.in_((RUN_FINISHED, GUARDED)),
        Activity.created_at >= day_start(tz, now),
    )
    if search_id is not None:
        query = query.where(Activity.search_id == search_id)
    elif today_thread:
        query = query.where(Activity.search_id.is_(None))
    return int(await session.scalar(query) or 0)


WHO = {"you": "You", "parley": "Parley", "system": "Parley"}


def _people(n: int) -> str:
    return "1 person" if n == 1 else f"{n} people"


async def describe(session: AsyncSession, rows: Sequence[Activity]) -> dict[uuid.UUID, str | None]:
    """The recruiter's words for each row, by row id; None for a row with no wording, or one
    whose news another row on the page already carries. Names and titles are looked up once per
    page."""
    c_ids = {r.candidate_id for r in rows if r.candidate_id}
    s_ids = {r.search_id for r in rows if r.search_id}
    names: dict[uuid.UUID, str] = {}
    person_of: dict[uuid.UUID, uuid.UUID] = {}
    if c_ids:
        people = await session.execute(
            select(Candidate.id, Person.name, Person.id)
            .join(Person, Person.id == Candidate.person_id)
            .where(Candidate.id.in_(c_ids))
        )
        for cid, name, pid in people.all():
            names[cid] = name
            person_of[cid] = pid
    # A never-contact entry that declined someone in the same change: the decline line says
    # why, so the entry's own line would repeat it.
    declined = {
        (str(person_of[r.candidate_id]), r.created_at)
        for r in rows
        if r.verb in ("candidate.declined", "candidate.bounced") and r.candidate_id in person_of
    }
    titles: dict[uuid.UUID, str] = {}
    if s_ids:
        found = await session.execute(select(Search.id, Search.title).where(Search.id.in_(s_ids)))
        titles = dict(found.all())
    out: dict[uuid.UUID, str | None] = {}
    for row in rows:
        name = str(row.data.get("name") or "") or (
            names.get(row.candidate_id, "") if row.candidate_id else ""
        )
        title = titles.get(row.search_id, "") if row.search_id else ""
        if (
            row.verb == "person.do_not_contact"
            and (str(row.data.get("person_id")), row.created_at) in declined
        ):
            out[row.id] = None
            continue
        out[row.id] = text_for(row, name or "a candidate", title or "a search")
    return out


def _stage_text(row: Activity, name: str, to: str) -> str | None:
    """None for contacted and replied, and for handed off by you: the send, the reply, Take
    over and Mark handled each have their own line."""
    you = row.actor == "you"
    words = {
        "approved": f"Approved {name}",
        "paused": f"Paused {name}",
        "resumed": f"Resumed {name}",
        "restarted": f"Picked up {name} again after an exclusion was lifted",
        "skipped": f"Skipped {name}",
        "new": f"Moved {name} back to waiting",
        "interested": f"{name} is interested",
        "handed_off": None if you else f"Handed {name} to you",
        "declined": f"Declined {name}" if you else f"{name} declined",
        "bounced": f"Couldn't reach {name}: every address bounced",
    }
    return words.get(to)


def _dollars(cents: JsonValue) -> str:
    amount = cents if isinstance(cents, int) else 0
    return f"${amount // 100:,}" if amount % 100 == 0 else f"${amount / 100:,.2f}"


def _message_label(data: Json) -> str:
    label = str(data.get("label") or "").strip().lower()
    return label or "message"


def text_for(row: Activity, name: str, title: str) -> str | None:
    verb, data = row.verb, row.data
    noun, _, done = verb.partition(".")
    if noun == "candidate" and verb != "candidate.matched":
        return _stage_text(row, name, done)
    label = _message_label(data)
    provider = PROVIDERS.get(str(data.get("provider")), "a service")
    count = data.get("count")
    texts: dict[str, str | None] = {
        "people.added": f"Added {_people(count if isinstance(count, int) else 0)} to {title}",
        "candidate.matched": f"Found {name} again and filled in what was missing",
        "message.drafted": f"Drafted the {label} to {name}",
        "message.approved": f"Approved the {label} to {name}",
        "message.edited": f"Edited the {label} to {name}",
        "message.discarded": f"Discarded the {label} to {name}",
        "message.cancelled": f"Cancelled the {label} to {name} before it went",
        "message.rewritten": f"Rewrote the draft to {name}",
        "message.sent": (
            f"Marked the LinkedIn {label} to {name} as sent"
            if data.get("channel") == "linkedin"
            else f"Sent the {label} to {name}"
        ),
        "message.failed": f"Held back the {label} to {name}",
        "message.received": f"{name} replied",
        # The reply has its own line ("Maya replied"), and what Parley did about it has one.
        "reply.read": None,
        "reply.taken_over": f"Took over the conversation with {name}",
        "handoff.handled": f"Marked the hand-off of {name} handled",
        "search.created": f"Created {title}",
        "search.started": f"Started {title}",
        "search.paused": f"Paused {title}",
        "search.resumed": f"Resumed {title}",
        "search.closed": f"Closed {title}",
        "brief.drafted": f"Drafted the plan for {title}",
        "brief.changed": (
            f"Changed the {SECTIONS.get(str(data.get('section')), str(data.get('section')))} "
            f"on {title}"
        ),
        "rules.changed": _rules_text(data, title if row.search_id else None),
        "person.do_not_contact": (
            f"{name} {DNC_WORDS.get(str(data.get('reason')), 'is on the never-contact list')}"
        ),
        "person.contactable": f"Removed {name} from never contact",
        "person.address_bounced": (
            f"An email to {name} bounced, so Parley will write to their next address"
        ),
        "connection.connected": f"Connected {provider}",
        "connection.removed": f"Disconnected {provider}",
        "connection.failed": (
            f"{PROVIDERS.get(str(data.get('provider')), 'A service')} stopped working"
        ),
        "proposal.accepted": "Accepted a suggestion",
        "proposal.dismissed": "Dismissed a suggestion",
        "account.paused": "Paused everything",
        "account.resumed": "Resumed everything",
        "plan.chosen": f"Chose the {data.get('plan')} plan",
        "plan.ended": (
            "The trial ended without a plan, so everything is paused"
            if data.get("was") == "trial"
            else "The plan ended, so everything is paused"
        ),
        "plan.payment_failed": "A payment for the plan failed. Stripe will try again",
        "plan.refunded": f"Refunded {_dollars(data.get('amount'))} of a payment for the plan",
        "file.uploaded": f"Uploaded {data.get('name') or 'a file'}",
        "brief.sent": "Wrote the morning brief",
        "search.find_more": f"Asked for more people for {title}",
        "proposal.made": f"Suggested a change to {title}" if row.search_id else "Made a suggestion",
        GUARDED: (
            f"Checked the {label} to {name} before sending it"
            if data.get("passed")
            else f"Held the {label} to {name} for you: {data.get('reason')}"
        ),
        "recruiter.emailed": (
            "Emailed you the daily digest"
            if str(data.get("key", "")).startswith("digest:")
            else "Emailed you about a hand-off"
        ),
        RUN_FINISHED: str(data["summary"]) if data.get("summary") else None,
    }
    return texts.get(verb)


def _rules_text(data: Json, title: str | None) -> str:
    listed = data.get("fields")
    fields = [RULE_FIELDS.get(str(f), str(f)) for f in listed] if isinstance(listed, list) else []
    what = f"the {join_words(fields)}" if fields else "the ground rules"
    return f"Changed {what} on {title}" if title else f"Changed {what}"
