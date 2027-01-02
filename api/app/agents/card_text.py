"""Card references a model writes as text instead of showing the card.

The conversation history shows earlier cards to the model as references such as
`[people card: proposed people in Staff ML Engineer]` (`context.Labels`). The prompts say never to
write one, since a card is shown with its tool, but a model sometimes copies the format into its
reply (Gemini more than Claude). The recruiter would then read the bracketed text where a card
should be.

`CardTextFilter` sits on the reply's text stream: it holds back anything that could be a
reference until it can tell, passes ordinary text through, and takes references out. `resolve`
turns a reference into the card it names when that's clear (the plan, the people or what needs
the recruiter in a search of theirs); one it can't place is dropped.
"""

import re
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cards import needs as needs_card
from app.cards import people as people_card
from app.cards import plan as plan_card
from app.tables import Search, User

REFERENCE = re.compile(r"\[(\w+) card(?:: ([^\]\n]{1,200}))?\]")
# How much text to hold back after a "[" before deciding it isn't a reference.
LONGEST = 240
FILTERS = ("proposed", "new", "approved", "skipped", "contacted", "declined", "bounced", "all")


@dataclass
class CardTextFilter:
    """Feed it the text as it streams; it returns the text to show and the references found."""

    held: str = ""
    found: list[tuple[str, str]] = field(default_factory=list)

    def feed(self, delta: str) -> tuple[str, list[tuple[str, str]]]:
        text = self.held + delta
        self.held = ""
        out: list[str] = []
        refs: list[tuple[str, str]] = []
        while text:
            start = text.find("[")
            if start == -1:
                out.append(text)
                break
            out.append(text[:start])
            text = text[start:]
            match = REFERENCE.match(text)
            if match:
                refs.append((match[1], (match[2] or "").strip()))
                text = text[match.end() :]
                continue
            end = text.find("]")
            if end == -1 and len(text) < LONGEST and "\n" not in text:
                # Could still become a reference: wait for more text.
                self.held = text
                break
            # Not a reference: show the "[" and carry on after it.
            out.append("[")
            text = text[1:]
        self.found.extend(refs)
        return "".join(out), refs

    def flush(self) -> str:
        """What's still held back when the stream ends: it was never a reference."""
        text, self.held = self.held, ""
        return text


def tidy(text: str) -> str:
    """The stored reply without the gaps a removed reference leaves."""
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


async def _search_named(
    session: AsyncSession, user: User, title: str, current: Search | None
) -> Search | None:
    if current is not None and (not title or title.casefold() == current.title.casefold()):
        return current
    if not title:
        return None
    found = await session.scalars(
        select(Search)
        .where(Search.user_id == user.id, func.lower(Search.title) == title.casefold())
        .limit(2)
    )
    rows = list(found)
    return rows[0] if len(rows) == 1 else None


async def resolve(
    session: AsyncSession, user: User, search: Search | None, card_type: str, label: str
) -> tuple[str, str] | None:
    """The card a reference names, as (type, ref), or None when it can't be placed."""
    if card_type == people_card.TYPE:
        which, _, title = label.partition(" people in ")
        which = which.strip().lower()
        found = await _search_named(session, user, title.strip(), search)
        if found is None:
            return None
        return people_card.TYPE, people_card.ref_of(found, which if which in FILTERS else "all")
    if card_type == plan_card.TYPE:
        title = label.removeprefix("the plan for ").strip()
        found = await _search_named(session, user, title, search)
        return (plan_card.TYPE, plan_card.ref_of(found)) if found is not None else None
    if card_type == needs_card.TYPE:
        return needs_card.TYPE, needs_card.ref_of(user, search.id if search else None)
    return None


def strip(text: str) -> str:
    """Text written in one go (not streamed) without any card references."""
    return tidy(REFERENCE.sub("", text))
