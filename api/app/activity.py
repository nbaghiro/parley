"""Activity in words: who did something and what, for the log route (plan sections 6 and 13).

Ground rules shows "Recent decisions": every approval, send, skip and change, with who made it
and why. `GET /api/log?decisions=true` returns the log rows in `DECISION_VERBS`, and every log
entry carries `who` and `text` from `describe`, written for the recruiter. Names and search
titles are looked up once per page, so a page costs two queries however long it is.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.tables import Candidate, Log, Message, Search

DECISION_VERBS = (
    "stage.changed",
    "draft.approved",
    "draft.discarded",
    "message.sent",
    "send.failed",
    "send.deferred",
    "search.started",
    "search.status_changed",
    "brief.section_set",
    "rules.changed",
    "block.added",
    "block.removed",
    "connection.saved",
    "connection.removed",
    "reply.taken_over",
    "handoff.resolved",
    "candidate.opted_out",
    "candidate.unsubscribed",
    "email.bounced",
)

WHO = {
    "user": "You",
    "planner": "Planner",
    "sourcer": "Sourcer",
    "writer": "Writer",
}

PROVIDERS = {
    "gmail": "Gmail",
    "pdl": "People Data Labs",
    "apollo": "Apollo",
    "findymail": "Findymail",
    "millionverifier": "MillionVerifier",
}

RULE_FIELDS = {
    "approval": "approval",
    "daily_limit": "daily limit",
    "quiet_hours": "quiet hours",
    "handoff": "hand-off rules",
    "footer": "email footer",
    "brief_at": "morning summary time",
}

SECTIONS = {"line": "bar", "handoff": "hand-off rules", "role": "role"}


@dataclass(frozen=True)
class Described:
    who: str
    text: str | None


def who(actor: str) -> str:
    return WHO.get(actor, "Parley")


def _join(parts: list[str]) -> str:
    if not parts:
        return ""
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _subject_id(row: Log, kind: str) -> uuid.UUID | None:
    k, _, ident = row.subject.partition(":")
    return _uuid(ident) if k == kind else None


async def describe(session: AsyncSession, rows: Sequence[Log]) -> dict[uuid.UUID, Described]:
    """`who` and `text` for each row, by row id. `text` is None for a verb with no wording."""
    message_ids = {m for r in rows if (m := _subject_id(r, "message"))}
    candidate_of: dict[uuid.UUID, uuid.UUID] = {}
    if message_ids:
        for m_id, c_id in (
            await session.execute(
                select(Message.id, Message.candidate_id).where(Message.id.in_(message_ids))
            )
        ).all():
            if c_id is not None:
                candidate_of[m_id] = c_id

    def candidate_id(row: Log) -> uuid.UUID | None:
        return (
            _uuid(row.data.get("candidate_id") or "")
            or _subject_id(row, "candidate")
            or candidate_of.get(_subject_id(row, "message") or uuid.UUID(int=0))
        )

    def search_id(row: Log) -> uuid.UUID | None:
        return _subject_id(row, "search") or _uuid(row.data.get("search_id") or "")

    c_ids = {c for r in rows if (c := candidate_id(r))}
    s_ids = {s for r in rows if (s := search_id(r))}
    names: dict[uuid.UUID, str] = {}
    if c_ids:
        found = await session.execute(
            select(Candidate.id, Candidate.name).where(Candidate.id.in_(c_ids))
        )
        names = {c_id: name for c_id, name in found.all()}
    titles: dict[uuid.UUID, str] = {}
    if s_ids:
        found = await session.execute(select(Search.id, Search.title).where(Search.id.in_(s_ids)))
        titles = {s_id: title for s_id, title in found.all()}

    out: dict[uuid.UUID, Described] = {}
    for row in rows:
        c = candidate_id(row)
        s = search_id(row)
        name = str(row.data.get("name") or "") or (names.get(c, "") if c else "") or "a candidate"
        title = titles.get(s, "") if s else ""
        out[row.id] = Described(who(row.actor), text_for(row, name, title or "a search"))
    return out


def _stage_text(row: Log, name: str) -> str | None:
    to = row.data.get("to")
    by_user = row.actor == "user"
    if to == "approved":
        return f"Approved {name}"
    if to == "skipped":
        return f"Skipped {name}"
    if to == "new":
        return f"Moved {name} back to review"
    if to == "contacted":
        return f"{name} was contacted"
    if to == "replied":
        return f"{name} replied"
    if to == "interested":
        return f"{name} is interested"
    if to == "handed_off":
        return f"Took over the conversation with {name}" if by_user else f"Handed {name} to you"
    if to == "declined":
        return f"Declined {name}" if by_user else f"{name} declined"
    return None


def text_for(row: Log, name: str, title: str) -> str | None:
    verb, data = row.verb, row.data
    if verb == "stage.changed":
        return _stage_text(row, name)
    if verb == "draft.approved":
        return f"Approved the message to {name}"
    if verb == "draft.discarded":
        return f"Discarded the message to {name}"
    if verb == "message.sent":
        if data.get("channel") == "linkedin":
            return f"Marked the LinkedIn message to {name} as sent"
        return f"Sent an email to {name}"
    if verb == "send.failed":
        return f"Held back the message to {name}"
    if verb == "send.deferred":
        return f"Moved the message to {name} to later"
    if verb == "search.started":
        return f"Started {title}"
    if verb == "search.status_changed":
        to = data.get("to")
        word = {"paused": "Paused", "closed": "Closed", "live": "Resumed"}.get(str(to))
        return f"{word} {title}" if word else None
    if verb == "brief.section_set":
        section = str(data.get("section") or "plan")
        return f"Changed the {SECTIONS.get(section, section)} on {title}"
    if verb == "rules.changed":
        fields = [RULE_FIELDS.get(str(f), str(f)) for f in data.get("fields") or []]
        return f"Changed the {_join(fields)}" if fields else "Changed the ground rules"
    if verb == "block.added":
        return f"Added {data.get('value', '')} to never contact"
    if verb == "block.removed":
        return f"Removed {data.get('value', '')} from never contact"
    if verb == "connection.saved":
        return f"Connected {PROVIDERS.get(str(data.get('provider')), 'a service')}"
    if verb == "connection.removed":
        return f"Disconnected {PROVIDERS.get(str(data.get('provider')), 'a service')}"
    if verb == "reply.taken_over":
        return f"Took over the conversation with {name}"
    if verb == "handoff.resolved":
        return f"Marked the hand-off of {name} done"
    if verb == "candidate.opted_out":
        return f"{name} asked not to be contacted again"
    if verb == "candidate.unsubscribed":
        return f"{name} unsubscribed"
    if verb == "email.bounced":
        return f"An email to {name} bounced"
    return None
