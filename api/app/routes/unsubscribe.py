"""Unsubscribe: `GET /u/{token}`, public, linked from every email.

The token is signed (`app.outreach.unsubscribe_token`) and names the recruiter, the candidate
and the address. Following it:

- marks the person `opted_out` (`person.do_not_contact`), which the recruiter can't lift;
- declines them in every search and cancels anything still waiting to go to them;
- answers a short page saying it's done. Following it again changes nothing and says the same.

`POST /u/{token}` does the same for mail clients' one-click unsubscribe (RFC 8058, the
`List-Unsubscribe-Post` header every email carries) and answers plain text.

An unsubscribe acts on the first request, with no confirmation step, so a link scanner that
fetches it would unsubscribe the person too. That errs on the side of the person asking.
"""

import html
from typing import Annotated

from fastapi import APIRouter, Path
from fastapi.responses import HTMLResponse, PlainTextResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import Session
from app.outreach import Unsubscribe, parse_unsubscribe
from app.people import by_address, stop_contact
from app.tables import Candidate, Person, User

router = APIRouter(tags=["unsubscribe"])

Token = Annotated[str, Path(max_length=1000)]


async def unsubscribe(session: AsyncSession, request: Unsubscribe) -> User | None:
    """Mark the person opted out. Returns the recruiter, or None when the link names one who
    no longer exists."""
    user = await session.get(User, request.user_id)
    if user is None:
        return None
    person = await session.scalar(
        select(Person)
        .join(Candidate, Candidate.person_id == Person.id)
        .where(Candidate.id == request.candidate_id, Candidate.user_id == user.id)
    )
    if person is None:
        person = await by_address(session, user.id, email=request.email, linkedin=None)
    if person is not None:
        await stop_contact(session, person, "opted_out", actor="system", why="Unsubscribed")
    return user


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{title}</title>
<style>
  body {{ margin: 0; background: #ffffff; color: #1b1b1a;
    font: 15px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }}
  main {{ max-width: 480px; margin: 18vh auto 0; padding: 0 16px; }}
  h1 {{ font-size: 22px; font-weight: 600; margin: 0 0 8px; }}
  p {{ margin: 0; color: #6b6b68; }}
  @media (prefers-color-scheme: dark) {{
    body {{ background: #131416; color: #ececee; }}
    p {{ color: #a1a3a9; }}
  }}
</style>
</head>
<body><main><h1>{title}</h1><p>{text}</p></main></body>
</html>
"""


def _page(title: str, text: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        PAGE.format(title=html.escape(title, quote=False), text=html.escape(text, quote=False)),
        status_code=status,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


INVALID = (
    "This unsubscribe link isn't valid. To stop hearing from the recruiter, reply to their email "
    "and ask them to stop."
)


@router.get("/u/{token}", response_class=HTMLResponse)
async def unsubscribe_page(token: Token, session: Session) -> HTMLResponse:
    request = parse_unsubscribe(token)
    if request is None:
        return _page("Link not valid", INVALID, 400)
    user = await unsubscribe(session, request)
    who = user.name if user else "The recruiter"
    return _page("You're unsubscribed", f"{who} won't email {request.email} again.")


@router.post("/u/{token}", response_class=PlainTextResponse)
async def unsubscribe_one_click(token: Token, session: Session) -> PlainTextResponse:
    request = parse_unsubscribe(token)
    if request is None:
        return PlainTextResponse(INVALID, status_code=400)
    await unsubscribe(session, request)
    return PlainTextResponse(f"Unsubscribed {request.email}.")
