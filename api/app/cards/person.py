"""The `person` card: one candidate, as the person sheet shows them.

Ref: `candidate:<id>`. Data: the profile and career, the fit and whether they're proposed, the
stage, every rubric line with its weight, verdict and evidence, how to reach them, where they
came from (`origin`), the next step (`candidate.next_step`) and the open decision about them,
if any.

Actions: `approve`, `skip` and `undo` (back to waiting), each refused with a reason when the
stage doesn't allow it. `resolve` marks a hand-off handled. `log_reply {body}` records a reply
the person sent on LinkedIn, which Parley can't read. `pause` and `resume` hold or release
everything for this one person, and `send_now` sends what's next without waiting for its day or
the grace period. The daily limit and quiet hours still apply, so it's refused (and not offered)
while either would hold the email. `cancel` stops an approved email that's waiting to go (its
day, or the grace period) and puts it back as a draft to approve.
`take_over`: the recruiter writes to this person from now on. Whatever Parley had waiting is
cancelled and they're handed over.
"""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import (
    addresses,
    candidates,
    checks,
    decisions,
    drafts,
    outreach,
    replies,
    scoring,
    signals,
    status,
)
from app.activity import record
from app.cards import draft as draft_card
from app.cards import reply as reply_card
from app.cards.base import Args, CardData, Ref, key_of, ref_uuid
from app.cards.people import Reach, left_out, reach_of
from app.people import elsewhere
from app.refusals import ActionRefused, BadArgs
from app.shapes import NextStep, Origin, Profile, VerdictResult, effective_rules
from app.stage import CONTACTED, IN_OUTREACH, MOVES, set_stage
from app.tables import Candidate, DoNotContact, Message, Person, Search, SearchStatus, Stage, User

TYPE = "person"


class VerdictLine(BaseModel):
    line: str
    weight: int
    # Null when this rubric line hasn't been scored for the person.
    result: VerdictResult | None
    evidence: str


class PersonCard(CardData):
    type: Literal["person"] = "person"
    candidate_id: str
    person_id: str
    search_id: str
    search_title: str
    search_status: SearchStatus
    name: str
    profile: Profile
    fit: int | None
    line: int
    proposed: bool
    reason: str
    stage: Stage
    verdicts: list[VerdictLine]
    reach: Reach
    origin: Origin
    # Never contact: why, or null.
    do_not_contact: DoNotContact | None
    next_step: NextStep | None
    # The next step in words, in the recruiter's time zone: "Follow-up to Priya sends Thu 9:00 AM
    # unless Priya replies".
    next_step_line: str
    # They're paused, their search is, or everything is (`candidates.is_paused`).
    paused: bool
    # The approved email waiting to go (its day or the grace period), which `cancel` stops.
    waiting_message_id: str | None
    # The open decision about this person (a proposal to approve, or a hand-off), if any.
    decision_id: str | None
    handoff_why: str | None
    created_at: datetime
    can_approve: bool
    can_skip: bool
    can_undo: bool
    # Handed to the recruiter and still in Needs you: `resolve` marks it handled.
    can_resolve: bool
    # Written to, so a reply they sent on LinkedIn can be recorded (`log_reply`).
    can_log_reply: bool
    can_pause: bool
    can_resume: bool
    can_send_now: bool
    can_cancel: bool
    can_take_over: bool


def ref_of(candidate: Candidate) -> str:
    return f"candidate:{candidate.id}"


async def _owned(session: AsyncSession, user: User, ref: Ref) -> tuple[Candidate, Person, Search]:
    return await candidates.owned(session, user, ref_uuid(ref, "candidate"))


async def _locked(session: AsyncSession, user: User, ref: Ref) -> tuple[Candidate, Person, Search]:
    """The candidate with their row held (`candidates.lock`), so what an action checks next
    is what the action before it left."""
    c, p, s = await _owned(session, user, ref)
    await candidates.lock(session, [c.id])
    return c, p, s


async def waiting_message(session: AsyncSession, c: Candidate) -> Message | None:
    """The approved email that hasn't gone yet, if any."""
    found: Message | None = await session.scalar(
        select(Message)
        .where(
            Message.candidate_id == c.id,
            Message.direction == "out",
            Message.channel == "email",
            Message.status == "approved",
        )
        .order_by(Message.created_at.desc())
        .limit(1)
    )
    return found


async def something_to_send(
    session: AsyncSession, c: Candidate, s: Search, user: User, waiting: Message | None
) -> bool:
    """Whether Send now has anything to act on: an approved email waiting, a sequence step
    not yet drafted, or the check-in a "not now" reply asked for. The intro is drafted as soon
    as someone is approved, so when the recruiter approves it first (Review everything, Approve
    intros, or a LinkedIn intro) there's nothing to bring forward until it's written."""
    if waiting is not None:
        return True
    if c.stage in ("approved", "contacted"):
        rules = effective_rules(user.rules, s.rules)
        held = await session.scalar(
            select(Message.id)
            .where(
                Message.candidate_id == c.id,
                Message.direction == "out",
                Message.status.in_(("draft", "failed", "sending")),
            )
            .limit(1)
        )
        if held is not None:
            return False
        n = await outreach.sent_steps(session, c.id)
        if n >= len(rules.sequence):
            return False
        if n > 0:
            return True
        return rules.sequence[0].channel == "email" and drafts.gate_for(rules, 0) == "approve"
    if c.stage == "replied":
        latest = await session.scalar(
            select(Message.intent)
            .where(Message.candidate_id == c.id, Message.direction == "in")
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(1)
        )
        return latest == "not_now"
    return False


def _can_take_over(c: Candidate, open_search: bool) -> bool:
    return open_search and "handed_off" in MOVES[c.stage] and c.stage != "new"


async def card(session: AsyncSession, user: User, c: Candidate, p: Person, s: Search) -> PersonCard:
    brief = s.brief
    verdicts = c.verdicts
    scored = scoring.score(c.stage, c.verdicts, brief)
    open_ = await decisions.open_for(session, user_id=c.user_id, candidate_id=c.id)
    person_d = next((d for d in open_ if d.kind == "person"), None)
    handoff_d = next((d for d in open_ if d.kind == "handoff"), None)
    chosen = handoff_d or person_d
    ref = ref_of(c)
    open_search = s.status != "closed"
    stage = c.stage
    tz = user.rules.quiet_hours.tz
    step = c.next_step
    waiting = await waiting_message(session, c)
    working = open_search and stage in IN_OUTREACH
    # Another search has them: the sheet says which, in place of the next step.
    held = await elsewhere(session, c, approved=True) if stage in ("new", "skipped") else None
    out = left_out(user.rules, p) or held is not None
    return PersonCard(
        key=key_of(TYPE, ref),
        ref=ref,
        candidate_id=str(c.id),
        person_id=str(p.id),
        search_id=str(s.id),
        search_title=s.title,
        search_status=s.status,
        name=p.name,
        profile=p.profile,
        fit=c.fit,
        line=brief.line.value,
        proposed=scoring.proposed(stage, c.fit, brief.line.value) and not out,
        reason=scored.reason,
        stage=stage,
        verdicts=[
            VerdictLine(line=x.line, weight=x.weight, result=x.result, evidence=x.evidence)
            for x in scoring.lines(verdicts, brief.rubric.value)
        ],
        reach=reach_of(p, (await addresses.sent_to(session, [c.id])).get(c.id, [])),
        origin=p.origin,
        do_not_contact=p.do_not_contact,
        next_step=step,
        next_step_line=held.note(p.name, tz) if held else status.step_line(step, p.name, tz),
        paused=candidates.is_paused(user, s, c),
        waiting_message_id=str(waiting.id) if waiting else None,
        decision_id=str(chosen.id) if chosen else None,
        handoff_why=str(handoff_d.payload.get("why") or "") if handoff_d else None,
        created_at=c.created_at,
        can_approve=open_search and stage in candidates.FROM["approve"] and not out,
        can_skip=open_search and stage in candidates.FROM["skip"],
        can_undo=open_search and stage in candidates.FROM["undo"],
        can_resolve=open_search and handoff_d is not None,
        can_log_reply=open_search and stage in CONTACTED,
        can_pause=working and c.paused_at is None,
        can_resume=open_search and c.paused_at is not None,
        can_send_now=working
        and s.status == "running"
        and user.paused_at is None
        and c.paused_at is None
        and await something_to_send(session, c, s, user, waiting)
        and await held_by_limits(session, user, s) is None,
        can_cancel=open_search and waiting is not None,
        can_take_over=_can_take_over(c, open_search),
    )


async def held_by_limits(session: AsyncSession, user: User, s: Search) -> checks.Check | None:
    """The daily limit or quiet hours would hold an email sent now. Send now doesn't skip
    them, and the next step already says when it goes, so it isn't offered."""
    rules = effective_rules(user.rules, s.rules)
    return await checks.limits(session, user.id, rules, datetime.now(UTC))


async def load(session: AsyncSession, user: User, ref: Ref) -> PersonCard:
    return await card(session, user, *await _owned(session, user, ref))


async def _decide(session: AsyncSession, user: User, ref: Ref, choice: candidates.Choice) -> None:
    c, p, s = await _owned(session, user, ref)
    # The person card is decided from the sheet, Needs you and Approve all alike, so the
    # activity line names no place.
    await candidates.decide(session, s, [(c, p)], choice, actor="you")


async def approve(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    await _decide(session, user, ref, "approve")


async def skip(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    await _decide(session, user, ref, "skip")


async def undo(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    await _decide(session, user, ref, "undo")


async def resolve(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    c, p, s = await _locked(session, user, ref)
    if s.status == "closed":
        raise ActionRefused("This search is closed, so its people can't change.")
    await replies.mark_handoff_done(session, user, c, p)


async def log_reply(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    c, p, s = await _owned(session, user, ref)
    body = args.get("body")
    if not isinstance(body, str):
        raise BadArgs("Paste what they wrote on LinkedIn.")
    await replies.record_linkedin_reply(session, s, c, p, body)


async def pause(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    c, p, _ = await _locked(session, user, ref)
    if c.paused_at is not None:
        return
    c.paused_at = datetime.now(UTC)
    await record(
        session,
        user_id=user.id,
        actor="you",
        verb="candidate.paused",
        search_id=c.search_id,
        candidate_id=c.id,
        data={"name": p.name},
    )
    signals.queue(session, signals.candidate_workflow(c.id), "pause")


async def resume(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    c, p, _ = await _locked(session, user, ref)
    if c.paused_at is None:
        return
    c.paused_at = None
    await record(
        session,
        user_id=user.id,
        actor="you",
        verb="candidate.resumed",
        search_id=c.search_id,
        candidate_id=c.id,
        data={"name": p.name},
    )
    signals.queue(session, signals.candidate_workflow(c.id), "resume")


async def send_now(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    c, p, s = await _owned(session, user, ref)
    if s.status != "running":
        raise ActionRefused("The search isn't running, so nothing is sent for it.")
    if user.paused_at is not None:
        raise ActionRefused("Everything is paused. Resume it first.")
    if c.stage not in IN_OUTREACH:
        raise ActionRefused(f"There's nothing waiting to go to {p.name}.")
    if c.paused_at is not None:
        raise ActionRefused(f"{p.name} is paused. Resume them first.")
    waiting = await waiting_message(session, c)
    if not await something_to_send(session, c, s, user, waiting):
        raise ActionRefused(f"There's nothing waiting to go to {p.name}.")
    held = await held_by_limits(session, user, s)
    if held is not None:
        raise ActionRefused(held.reason)
    signals.queue(session, signals.candidate_workflow(c.id), "send_now")


async def cancel(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    c, p, _ = await _owned(session, user, ref)
    waiting = await waiting_message(session, c)
    if waiting is None:
        raise ActionRefused(f"Nothing is waiting to go to {p.name}.")
    await draft_card.cancel(session, user, Ref("message", str(waiting.id)), {})


async def take_over(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    c, p, s = await _owned(session, user, ref)
    if s.status == "closed":
        raise ActionRefused("This search is closed, so its people can't change.")
    reply_d = await decisions.open_one(session, user_id=user.id, kind="reply", candidate_id=c.id)
    if reply_d is not None:
        # The reply card holds the reply's row first, as its own buttons do.
        await reply_card.take_over(
            session, user, Ref("message", str(reply_d.payload["reply_id"])), {}
        )
        return
    await candidates.lock(session, [c.id])
    if not _can_take_over(c, True):
        words = {
            "approved": "hasn't been written to yet. Pause or skip them instead",
            "handed_off": "already handed to you",
            "declined": "declined",
            "bounced": "unreachable at every address",
            "skipped": "skipped",
        }.get(c.stage, "not in a conversation")
        raise ActionRefused(f"{p.name} is {words}.")
    handoff = await decisions.open_one(session, user_id=user.id, kind="handoff", candidate_id=c.id)
    await candidates.drop_unsent(session, c, why="You took over")
    if handoff is not None:
        await decisions.resolve(session, handoff, {"reply_myself": True})
    await set_stage(session, c, "handed_off", actor="you", why="You took over", name=p.name)
    await record(
        session,
        user_id=user.id,
        actor="you",
        verb="reply.taken_over",
        search_id=c.search_id,
        candidate_id=c.id,
        data={"name": p.name},
    )


ACTIONS = {
    "approve": approve,
    "skip": skip,
    "undo": undo,
    "resolve": resolve,
    "log_reply": log_reply,
    "pause": pause,
    "resume": resume,
    "send_now": send_now,
    "cancel": cancel,
    "take_over": take_over,
}
