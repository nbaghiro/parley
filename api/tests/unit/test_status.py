"""The status line and next-step wording, in the recruiter's time zone."""

from datetime import UTC, datetime

from app.shapes import NextStep
from app.status import search_line, step_line, when
from app.tables import ClosedReason, SearchStatus

TZ = "America/Toronto"
# Tuesday 1 December 2026, 10:00 in Toronto.
NOW = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)


def at(day: int, hour: int) -> datetime:
    return datetime(2026, 12, day, hour, 0, tzinfo=UTC)


def test_when_reads_relative_to_the_recruiters_day() -> None:
    assert when(at(1, 18), TZ, NOW) == "today 13:00"
    assert when(at(2, 14), TZ, NOW) == "tomorrow 9:00"
    assert when(at(4, 14), TZ, NOW) == "Fri 9:00"
    assert when(at(14, 14), TZ, NOW) == "Dec 14 9:00"
    assert when(at(1, 10), TZ, NOW) == "now"
    # 02:00 UTC on the 2nd is still the 1st in Toronto.
    assert when(at(2, 2), TZ, NOW) == "today 21:00"


def test_step_lines() -> None:
    follow = NextStep(kind="send", label="Follow-up 2", at=at(3, 14))
    assert (
        step_line(follow, "Priya Raman", TZ, NOW)
        == "Follow-up 2 sends Thu 9:00 unless Priya replies"
    )
    answer = NextStep(kind="send", label="Answer", at=at(1, 18))
    assert step_line(answer, "Priya Raman", TZ, NOW) == "Answer sends today 13:00"
    wait = NextStep(kind="wait_reply", at=at(8, 14))
    assert step_line(wait, "Priya Raman", TZ, NOW) == "Waiting for Priya's reply until Dec 8 9:00"
    you = NextStep(kind="wait_you", label="Waiting for you")
    assert step_line(you, "Priya Raman", TZ, NOW) == "Waiting for you"
    check = NextStep(kind="check_in", at=at(2, 14))
    assert step_line(check, "Priya Raman", TZ, NOW) == "Checking in with Priya tomorrow 9:00"
    assert step_line(None, "Priya Raman", TZ, NOW) == "Nothing planned"
    assert step_line(NextStep(kind="none"), "Priya", TZ, NOW) == "Nothing planned"
    # A send held by a pause (the person's, the search's or the whole account's) says so.
    assert step_line(NextStep(kind="none", label="Paused"), "Priya", TZ, NOW) == "Paused"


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
    assert line("running", at(2, 14), 0) == "Running · 18 in outreach · next send tomorrow 9:00"
    assert line("running", None, 3) == "Running · 18 in outreach · 3 waiting for you"
    assert line("paused", at(2, 14), 0) == "Paused · 18 in outreach"
    assert line("draft", None, 0).startswith("Draft")
    assert line("closed", None, 0, "filled") == "Closed, filled"
