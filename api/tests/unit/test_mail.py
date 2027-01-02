"""Reading mail for the mailbox sync (`.docs/agents.md` section 2.3): replies, bounces and
complaints, from sample messages shaped the way Gmail, Outlook and a feedback loop write them."""

import uuid
from pathlib import Path

import pytest

from app import mail
from app.providers.gmail import Fetched

SAMPLES = Path(__file__).resolve().parents[1] / "fixtures" / "mail"
MAILBOX = "avery@example.com"


def fetched(name: str, *, labels: tuple[str, ...] = ("INBOX",), thread: str = "t1") -> Fetched:
    return Fetched(
        id=f"g-{name}", thread_id=thread, labels=labels, raw=(SAMPLES / name).read_bytes()
    )


def parley(n: int) -> uuid.UUID:
    return uuid.UUID(f"0193a1b2-0000-7000-8000-{n:012d}")


def test_a_gmail_reply_is_read_without_the_quoted_message() -> None:
    item = mail.read(fetched("gmail-reply.eml", thread="thread-9"), MAILBOX)
    assert isinstance(item, mail.Reply)
    assert item.sender == "maya@lumenpay.example"
    assert item.subject == "Re: Senior Backend Engineer at Northwind"
    assert item.text == (
        "Hi Avery,\n\nThanks for getting in touch. Is the role open to someone in Montréal, or "
        "is it Toronto only?\n\nMaya"
    )
    assert item.rfc_id == "<CAF3x9k2Lr8Q@mail.gmail.com>"
    assert item.refs == (parley(1),)
    assert item.thread_id == "thread-9"
    assert item.received_at is not None
    assert item.received_at.year == 2026
    assert item.automatic is False


def test_an_outlook_reply_loses_its_signature_line_and_the_original() -> None:
    item = mail.read(fetched("outlook-reply.eml"), MAILBOX)
    assert isinstance(item, mail.Reply)
    assert item.text == "Not right now, thanks. Maybe check back in a few months.\n\nTomas"
    assert item.refs == (parley(2),)


def test_an_out_of_office_answer_is_automatic() -> None:
    item = mail.read(fetched("out-of-office.eml"), MAILBOX)
    assert isinstance(item, mail.Reply)
    assert item.automatic


def test_gmails_bounce_names_the_address_and_the_message() -> None:
    item = mail.read(fetched("gmail-bounce.eml"), MAILBOX)
    assert isinstance(item, mail.Bounce)
    assert item.kind == "bounce"
    assert item.permanent
    assert item.recipients == ("nobody@lumenpay.example",)
    assert item.status == "5.1.1"
    assert item.refs == (parley(3),)


def test_a_delay_is_not_a_bounce() -> None:
    item = mail.read(fetched("delay.eml"), MAILBOX)
    assert isinstance(item, mail.Bounce)
    assert item.permanent is False
    assert item.status == "4.4.7"
    assert item.recipients == ("slow@lumenpay.example",)


def test_a_feedback_loop_report_is_a_complaint() -> None:
    item = mail.read(fetched("complaint.eml"), MAILBOX)
    assert isinstance(item, mail.Bounce)
    assert item.kind == "complaint"
    assert item.permanent
    assert item.recipients == ("maya@lumenpay.example",)
    assert item.refs == (parley(4),)


@pytest.mark.parametrize("labels", [("SENT",), ("DRAFT",)])
def test_the_mailboxs_own_mail_is_skipped(labels: tuple[str, ...]) -> None:
    assert isinstance(mail.read(fetched("gmail-reply.eml", labels=labels), MAILBOX), mail.Own)


def test_mail_from_the_connected_address_is_skipped() -> None:
    raw = (
        b"From: Avery Chen <Avery@Example.com>\r\nTo: maya@lumenpay.example\r\n"
        b"Subject: Hello\r\n\r\nHi\r\n"
    )
    item = mail.read(Fetched("g1", "t1", ("INBOX",), raw), MAILBOX)
    assert isinstance(item, mail.Own)


def test_an_html_only_reply_is_read_as_text() -> None:
    raw = (
        b"From: Maya <maya@lumenpay.example>\r\nTo: avery@example.com\r\nSubject: Re: Hi\r\n"
        b"Content-Type: text/html; charset=utf-8\r\n\r\n"
        b"<div>Sounds good &amp; I&#39;m free Tuesday.<br>Maya</div>"
        b"<div class=gmail_quote>On Mon, Avery wrote:</div>\r\n"
    )
    item = mail.read(Fetched("g1", "t1", ("INBOX",), raw), MAILBOX)
    assert isinstance(item, mail.Reply)
    assert item.text == "Sounds good & I'm free Tuesday.\nMaya"


# Gmail wraps its attribution line when it's long, after the name or inside the address.
GMAIL_ON = "On Fri, Jan 1, 2027 at 9:14 AM Avery Cole"


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("Yes please.\r\n\r\n> earlier\r\n> more", "Yes please."),
        ("Sure.\n\n-----Original Message-----\nFrom: x", "Sure."),
        ("Le mardi, Avery a écrit :\n> salut", ""),
        ("One\n\n\n\nTwo", "One\n\nTwo"),
        (
            "Thursday works.\n\n" + GMAIL_ON + " <avery.cole@example.com>\nwrote:\n\n> Hi there,",
            "Thursday works.",
        ),
        (
            "Thursday works.\n\n" + GMAIL_ON + " <\navery.cole@example.com> wrote:\n\n> Hi there,",
            "Thursday works.",
        ),
        (
            "On Friday I start somewhere new.\nThanks anyway.",
            "On Friday I start somewhere new.\nThanks anyway.",
        ),
    ],
)
def test_clean_reply(text: str, kept: str) -> None:
    assert mail.clean_reply(text) == kept
