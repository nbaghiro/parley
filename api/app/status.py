"""The "what happens next" lines: a search's status line and a candidate's next step, in the
recruiter's time zone ("Running · 18 in outreach · next send tomorrow 9:00 AM", "Follow-up to
Priya sends Thu 9:00 AM unless Priya replies")."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.shapes import NextStep
from app.tables import ClosedReason, SearchStatus


def clock_label(at: datetime, tz: str) -> str:
    """`9:00 AM`: the time of day in `tz` on the 12-hour clock."""
    local = at.astimezone(ZoneInfo(tz))
    return f"{local.hour % 12 or 12}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"


def when(at: datetime, tz: str, now: datetime | None = None) -> str:
    """`today 9:00 AM`, `tomorrow 9:00 AM`, `Thu 9:00 AM` within the week, `Dec 14 9:00 AM`
    after it, on the 12-hour clock the rest of the app uses. A moment already past reads as
    `now`."""
    zone = ZoneInfo(tz)
    current = (now or datetime.now(UTC)).astimezone(zone)
    local = at.astimezone(zone)
    if local <= current:
        return "now"
    clock = clock_label(at, tz)
    days = (local.date() - current.date()).days
    if days == 0:
        return f"today {clock}"
    if days == 1:
        return f"tomorrow {clock}"
    if days < 7:
        return f"{local.strftime('%a')} {clock}"
    return f"{local.strftime('%b')} {local.day} {clock}"


def first_name(name: str) -> str:
    parts = name.split()
    return parts[0] if parts else name


def join_words(items: list[str], shown: int | None = None) -> str:
    """ "A", "A and B", "A, B and C"; past `shown` items, "A, B and 4 more"."""
    if not items:
        return ""
    if shown is not None and len(items) > shown:
        return ", ".join(items[:shown]) + f" and {len(items) - shown} more"
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def step_line(
    step: NextStep | None,
    name: str,
    tz: str,
    now: datetime | None = None,
    *,
    proposed: bool | None = None,
) -> str:
    """One candidate's next step, for the person sheet and the People list. `proposed` is given
    for someone still new: with nothing planned, they wait for approval or sit below the line."""
    first = first_name(name)
    if step is None:
        if proposed is not None:
            return "Waiting for your approval" if proposed else "Below the fit line"
        return "Nothing planned"
    if step.kind == "none":
        return step.label or "Nothing planned"
    if step.kind == "wait_you":
        return step.label or "Waiting for you"
    at = when(step.at, tz, now) if step.at else ""
    label = step.label or "Next message"
    if step.kind == "send":
        line = f"{label} sends {at}" if at else f"{label} is ready to send"
        return f"{line} unless {first} replies" if step.until_reply else line
    if step.kind == "wait_reply":
        return f"Waiting for {first}'s reply until {at}" if at else f"Waiting for {first}'s reply"
    return f"Checking in with {first} {at}" if at else f"Checking in with {first} later"


# Why a search closed, as Activity shows it under "Closed <search>".
CLOSED_WHY: dict[ClosedReason, str] = {
    "filled": "The role is filled",
    "cancelled": "The search was cancelled",
}


def search_line(
    *,
    status: SearchStatus,
    closed_reason: ClosedReason | None,
    in_outreach: int,
    next_send: datetime | None,
    needs: int,
    tz: str,
    now: datetime | None = None,
) -> str:
    if status == "closed":
        return f"Closed, {closed_reason or 'cancelled'}"
    if status == "draft":
        return "Draft · press Start when the plan is ready"
    parts = ["Running" if status == "running" else "Paused", f"{in_outreach} in outreach"]
    if status == "running" and next_send is not None:
        parts.append(f"next send {when(next_send, tz, now)}")
    if needs:
        parts.append(f"{needs} waiting for you")
    return " · ".join(parts)


def soonest(steps: list[NextStep]) -> datetime | None:
    times = [s.at for s in steps if s.kind == "send" and s.at is not None]
    return min(times) if times else None
