"""The time-based send checks, the block list's values, the email as rendered, and unsubscribe
tokens (`.docs/data-model.md` section 4.4)."""

import uuid
from datetime import UTC, datetime
from email import message_from_bytes

import pytest

from app.activities.candidate import check_in_time
from app.activity import day_start
from app.checks import next_day, quiet_until
from app.outreach import parse_unsubscribe, render, unsubscribe_token
from app.refusals import BadArgs
from app.replies import check_text
from app.routes.never_contact import normalize
from app.shapes import Footer, QuietHours, Rules
from app.tables import Candidate, Message, Person, User

TORONTO = "America/Toronto"


def rules(start: str, end: str, tz: str = TORONTO) -> Rules:
    return Rules(quiet_hours=QuietHours(**{"from": start, "to": end, "tz": tz}))


def at(text: str) -> datetime:
    """A UTC instant from an ISO string with an offset."""
    return datetime.fromisoformat(text).astimezone(UTC)


@pytest.mark.parametrize(
    ("now", "ends"),
    [
        # 19:00 to 08:00 in Toronto (UTC-5 in winter).
        ("2026-12-01T21:30:00-05:00", "2026-12-02T08:00:00-05:00"),
        ("2026-12-02T06:00:00-05:00", "2026-12-02T08:00:00-05:00"),
        ("2026-12-02T19:00:00-05:00", "2026-12-03T08:00:00-05:00"),
        ("2026-12-02T08:00:00-05:00", None),
        ("2026-12-02T12:00:00-05:00", None),
    ],
)
def test_overnight_quiet_hours(now: str, ends: str | None) -> None:
    found = quiet_until(rules("19:00", "08:00"), at(now))
    assert found == (at(ends) if ends else None)


def test_daytime_quiet_hours_and_none() -> None:
    lunch = rules("12:00", "13:00")
    assert quiet_until(lunch, at("2026-12-02T12:30:00-05:00")) == at("2026-12-02T13:00:00-05:00")
    assert quiet_until(lunch, at("2026-12-02T13:00:00-05:00")) is None
    assert quiet_until(rules("00:00", "00:00"), at("2026-12-02T03:00:00-05:00")) is None


def test_quiet_hours_follow_daylight_saving() -> None:
    # 2026-11-01 02:00 is when Toronto falls back to UTC-5.
    found = quiet_until(rules("19:00", "08:00"), at("2026-10-31T23:00:00-04:00"))
    assert found == at("2026-11-01T08:00:00-05:00")


@pytest.mark.parametrize(
    ("now", "ends"),
    [
        # 01:30 happens twice in Toronto on 2026-11-01: at 05:30 UTC, then at 06:30 UTC.
        ("2026-11-01T00:30:00-04:00", "2026-11-01T01:30:00-04:00"),
        ("2026-11-01T01:10:00-04:00", "2026-11-01T01:30:00-04:00"),
        ("2026-11-01T01:10:00-05:00", "2026-11-01T01:30:00-05:00"),
    ],
)
def test_quiet_hours_ending_in_the_hour_the_clocks_go_back(now: str, ends: str) -> None:
    found = quiet_until(rules("19:00", "01:30"), at(now))
    assert found == at(ends)
    assert found > at(now)


def test_quiet_hours_ending_in_the_hour_the_clocks_skip() -> None:
    # 02:30 never happens in Toronto on 2026-03-08: the clocks go from 02:00 to 03:00.
    found = quiet_until(rules("19:00", "02:30"), at("2026-03-08T01:50:00-05:00"))
    assert found == at("2026-03-08T03:30:00-04:00")


@pytest.mark.parametrize(
    ("not_now", "check_in"),
    [
        # Toronto moves to UTC-4 on 2027-03-14: 90 days is then an hour short of 2,160 hours.
        ("2026-12-31T23:11:00-05:00", "2027-03-31T23:11:00-04:00"),
        # 02:30 never happens on 2027-03-14, so it's read as 03:30.
        ("2026-12-14T02:30:00-05:00", "2027-03-14T03:30:00-04:00"),
        # 01:30 happens twice on 2027-11-07: the first one.
        ("2027-08-09T01:30:00-04:00", "2027-11-07T01:30:00-04:00"),
    ],
)
def test_a_check_in_keeps_the_wall_clock_time_across_daylight_saving(
    not_now: str, check_in: str
) -> None:
    assert check_in_time(at(not_now), TORONTO) == at(check_in)


def test_days_in_the_recruiters_zone() -> None:
    now = at("2026-12-02T23:30:00-05:00")  # already the 3rd in UTC
    assert day_start(TORONTO, now) == at("2026-12-02T00:00:00-05:00")
    assert next_day(TORONTO, now) == at("2026-12-03T00:00:00-05:00")


@pytest.mark.parametrize(
    ("value", "normal"),
    [
        (" Maya@LumenPay.example ", ("maya@lumenpay.example", None)),
        (
            "https://ca.linkedin.com/in/maya-okafor/",
            (None, "https://www.linkedin.com/in/maya-okafor"),
        ),
        ("linkedin.com/in/maya-okafor?trk=x", (None, "https://www.linkedin.com/in/maya-okafor")),
        ("lumenpay.example", None),
        ("https://linkedin.com/company/lumen", None),
        ("", None),
    ],
)
def test_never_contact_values(value: str, normal: tuple[str | None, str | None] | None) -> None:
    assert normalize(value) == normal


def test_unsubscribe_tokens_are_signed() -> None:
    user_id, candidate_id = uuid.uuid4(), uuid.uuid4()
    token = unsubscribe_token(user_id, candidate_id, "Maya@Example.com")
    parsed = parse_unsubscribe(token)
    assert parsed is not None
    assert (parsed.user_id, parsed.candidate_id, parsed.email) == (
        user_id,
        candidate_id,
        "maya@example.com",
    )
    body, mac = token.rsplit(".", 1)
    assert parse_unsubscribe(f"{body}.{'0' * len(mac)}") is None
    assert parse_unsubscribe("junk") is None


def test_the_email_as_rendered() -> None:
    user = User(id=uuid.uuid4(), name="Avery Chen", email="avery@example.com")
    candidate = Candidate(id=uuid.uuid4())
    person = Person(name="Tomás Álvarez")
    parent = Message(id=uuid.uuid4())
    message = Message(id=uuid.uuid4(), subject="Re: Payments at Northwind", body=" Hi Tomás. \n")
    footer = Footer(name="Avery Chen, Chen Talent", address="100 King St W, Toronto ON")
    rendered = render(
        user=user,
        rules=Rules(footer=footer),
        sender="avery@chentalent.example",
        candidate=candidate,
        person=person,
        address="tomas@harbour.example",
        message=message,
        replying_to=parent,
    )
    parsed = message_from_bytes(rendered.raw())
    assert parsed["Message-ID"] == f"<parley-{message.id}@chentalent.example>"
    assert parsed["In-Reply-To"] == f"<parley-{parent.id}@chentalent.example>"
    assert parsed["References"] == parsed["In-Reply-To"]
    assert parsed["List-Unsubscribe"] == f"<{rendered.unsubscribe}>"
    assert rendered.text == (
        "Hi Tomás.\n\n--\nAvery Chen, Chen Talent\n100 King St W, Toronto ON\n\n"
        f"If you'd rather not hear from me again, unsubscribe here: {rendered.unsubscribe}\n"
    )
    assert "—" not in rendered.text


def test_check_text_folds_a_subject_onto_one_line() -> None:
    assert check_text("email", "Hello\nthere", "body") == ("Hello there", "body")
    assert check_text("email", " A\r\n\tB ", " body ") == ("A B", "body")


def test_check_text_holds_an_inmail_to_linkedin_limits() -> None:
    assert check_text("linkedin", " Payments\nrole ", " Hi Maya ", inmail=True) == (
        "Payments role",
        "Hi Maya",
    )
    assert check_text("linkedin", "Payments", "x" * 1_900, inmail=True)[1] == "x" * 1_900
    with pytest.raises(BadArgs, match="Add a subject line for the InMail"):
        check_text("linkedin", " ", "Hi Maya", inmail=True)
    with pytest.raises(BadArgs, match="InMail subjects are limited to 200 characters"):
        check_text("linkedin", "s" * 201, "Hi Maya", inmail=True)
    with pytest.raises(
        BadArgs, match=r"InMails are limited to 1,900 characters\. This one has 1,901\."
    ):
        check_text("linkedin", "Payments", "x" * 1_901, inmail=True)
    # A connection note stays at 200 characters and has no subject.
    assert check_text("linkedin", "Payments", "Hi Maya") == (None, "Hi Maya")
    with pytest.raises(BadArgs, match="LinkedIn notes are limited to 200 characters"):
        check_text("linkedin", "", "x" * 201)
