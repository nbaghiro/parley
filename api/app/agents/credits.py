"""Provider credits per search (`.docs/agent-runtime.md` section 4.5).

Tools with the `spend` effect (searching people, enriching a profile, finding or verifying an
email) charge the run (`RunContext.charge`), and the run's `run.finished` row records what it
spent. The check of an address just before it's sent (`app.sending.prepare`) is outside any
run, so it writes its own `email.verified` row with the credit. A search may spend its
effective `rules.credits`. Once it has, the runtime refuses the next `spend` tool, a send that
needs its address checked waits, and a `proposal` decision asks to raise the allowance, keyed
by the allowance so it's asked once per level. A tool that pays per person (filling in imported
profiles, verifying each of someone's addresses) checks before each one (`has_left`) and stops
at 0, so one call can't go past the allowance; an import itself costs nothing and always runs.

A sourcing round leaves a fifth of what's left (`reserve`) for finding and verifying the
addresses of the people the recruiter approves from it. Raising the allowance restarts the
sequence of anyone approved who is still waiting for their intro.
"""

import uuid

from sqlalchemy import Integer, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import decisions, signals
from app.activity import RUN_FINISHED, record
from app.agents.runtime import RunContext, ToolFailed
from app.shapes import effective_rules
from app.tables import Activity, Candidate, Decision, Search, User

CEILING = 100_000
# An address checked just before a send, outside any agent run.
VERIFIED = "email.verified"


async def spent(session: AsyncSession, search_id: uuid.UUID) -> int:
    """Credits the search has spent, from its runs' `run.finished` rows and the checks made
    just before a send."""
    total = await session.scalar(
        select(func.coalesce(func.sum(Activity.data["credits"].astext.cast(Integer)), 0)).where(
            Activity.search_id == search_id,
            Activity.verb.in_((RUN_FINISHED, VERIFIED)),
            Activity.data.has_key("credits"),
        )
    )
    return int(total or 0)


def allowance(user: User, search: Search) -> int:
    return effective_rules(user.rules, search.rules).credits


def reserve(left: int) -> int:
    """Credits a sourcing round leaves for the outreach to the people it finds."""
    return max(0, left) // 5


def raised(current: int) -> int:
    return min(CEILING, max(100, current * 2))


async def left(session: AsyncSession, user: User, search: Search) -> int:
    return allowance(user, search) - await spent(session, search.id)


async def charge_check(
    session: AsyncSession, user: User, search: Search, candidate: Candidate, result: str
) -> None:
    """One credit for an address checked just before a send."""
    await record(
        session,
        user_id=user.id,
        actor="parley",
        verb=VERIFIED,
        search_id=search.id,
        candidate_id=candidate.id,
        data={"credits": 1, "result": result},
    )


async def remaining(ctx: RunContext) -> int | None:
    """Credits the run's search has left, counting what this run has spent so far."""
    if ctx.search is None:
        return None
    return allowance(ctx.user, ctx.search) - await spent(ctx.session, ctx.search.id) - ctx.credits


async def ask_to_raise(session: AsyncSession, user: User, search: Search) -> Decision:
    current = allowance(user, search)
    new = raised(current)
    return await decisions.ask(
        session,
        user_id=user.id,
        kind="proposal",
        workflow_id=signals.search_workflow(search.id),
        key=f"credits:{current}",
        search_id=search.id,
        payload={
            "change": {"credits": new},
            "why": (
                f"{search.title} has used its {current} provider credits, so Parley can't look "
                f"for more people or find and verify email addresses for it. Raise the "
                f"allowance to {new} to carry on."
            ),
        },
    )


async def has_left(ctx: RunContext) -> bool:
    """Whether the run's search can spend another credit. A tool that pays per person checks
    before each one and stops at 0 (`ran_out`), so one call can't overspend the allowance."""
    left = await remaining(ctx)
    return left is None or left > 0


async def ran_out(ctx: RunContext) -> None:
    """The search has spent its credits: ask once per level to raise them, and show the ask in
    the run's reply."""
    # Cards import the send path, which imports this module.
    from app.cards import proposal as proposal_card

    assert ctx.search is not None
    d = await ask_to_raise(ctx.session, ctx.user, ctx.search)
    asked = ctx.inputs.proposals
    if str(d.id) not in asked:
        asked.append(str(d.id))
    ctx.show(proposal_card.TYPE, proposal_card.ref_of(d))


async def ensure(ctx: RunContext) -> None:
    """Refuse a `spend` tool when the search has no credits left, and ask to raise them."""
    if await has_left(ctx):
        return
    await ran_out(ctx)
    raise ToolFailed(
        "This search has used its provider credit allowance, so nothing more can be searched, "
        "enriched or verified for it. The recruiter has been asked whether to raise it."
    )
