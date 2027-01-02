"""The status line and next-step wording, in the recruiter's time zone."""

from datetime import UTC, datetime
from typing import get_args

from app.shapes import NextStep
from app.status import CLOSED_WHY, search_line, step_line, when
from app.tables import ClosedReason, SearchStatus

TZ = "America/Toronto"
# Tuesday 1 December 2026, 10:00 in Toronto.
NOW = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)


def at(day: int, hour: int) -> datetime:
    return datetime(2026, 12, day, hour, 0, tzinfo=UTC)


def test_when_reads_relative_to_the_recruiters_day() -> None:
    assert when(at(1, 18), TZ, NOW) == "today 1:00 PM"
    assert when(at(2, 14), TZ, NOW) == "tomorrow 9:00 AM"
    assert when(at(4, 14), TZ, NOW) == "Fri 9:00 AM"
    assert when(at(14, 14), TZ, NOW) == "Dec 14 9:00 AM"
    assert when(at(1, 10), TZ, NOW) == "now"
    # 02:00 UTC on the 2nd is still the 1st in Toronto.
    assert when(at(2, 2), TZ, NOW) == "today 9:00 PM"
    assert when(at(2, 5), TZ, NOW) == "tomorrow 12:00 AM"
    assert when(at(1, 17), TZ, NOW) == "today 12:00 PM"


def test_step_lines() -> None:
    # The labels the candidate workflow shows.
    follow = NextStep(kind="send", label="Follow-up 2 to Priya", at=at(3, 14))
    assert (
        step_line(follow, "Priya Raman", TZ, NOW)
        == "Follow-up 2 to Priya sends Thu 9:00 AM unless Priya replies"
    )
    answer = NextStep(kind="send", label="Answer to Priya", at=at(1, 18), until_reply=False)
    assert step_line(answer, "Priya Raman", TZ, NOW) == "Answer to Priya sends today 1:00 PM"
    wait = NextStep(kind="wait_reply", at=at(8, 14))
    assert (
        step_line(wait, "Priya Raman", TZ, NOW) == "Waiting for Priya's reply until Dec 8 9:00 AM"
    )
    you = NextStep(kind="wait_you", label="Waiting for you")
    assert step_line(you, "Priya Raman", TZ, NOW) == "Waiting for you"
    check = NextStep(kind="check_in", at=at(2, 14))
    assert step_line(check, "Priya Raman", TZ, NOW) == "Checking in with Priya tomorrow 9:00 AM"
    assert step_line(None, "Priya Raman", TZ, NOW) == "Nothing planned"
    assert step_line(NextStep(kind="none"), "Priya", TZ, NOW) == "Nothing planned"
    # A send held by a pause (the person's, the search's or the whole account's) says so.
    assert step_line(NextStep(kind="none", label="Paused"), "Priya", TZ, NOW) == "Paused"


def test_a_new_person_with_nothing_planned_says_whether_they_wait_for_approval() -> None:
    assert step_line(None, "Priya", TZ, NOW, proposed=True) == "Waiting for your approval"
    assert step_line(None, "Priya", TZ, NOW, proposed=False) == "Below the fit line"
    follow = NextStep(kind="send", label="Intro to Priya", at=at(3, 14), until_reply=False)
    assert step_line(follow, "Priya", TZ, NOW, proposed=True) == "Intro to Priya sends Thu 9:00 AM"


def line(
    status: SearchStatus, next_send: datetime | None, needs: int, reason: ClosedReason | None = None
) -> str:
    return search_line(
        status=status,
        closed_reason=reason,
        in_outreach=18,
        next_send=next_send,
        needs=needs,
        tz=TZ,
        now=NOW,
    )


def test_search_lines() -> None:
    assert line("running", at(2, 14), 0) == "Running · 18 in outreach · next send tomorrow 9:00 AM"
    assert line("running", None, 3) == "Running · 18 in outreach · 3 waiting for you"
    assert line("paused", at(2, 14), 0) == "Paused · 18 in outreach"
    assert line("draft", None, 0).startswith("Draft")
    assert line("closed", None, 0, "filled") == "Closed, filled"


def test_every_close_reason_has_words() -> None:
    assert set(CLOSED_WHY) == set(get_args(ClosedReason))
