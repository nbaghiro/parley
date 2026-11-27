import smtplib
from email.message import EmailMessage
from typing import Any

import httpx
import pytest
import respx

from app import mail
from app.providers.resend import Resend, ResendError


def test_verification_email_has_both_parts_and_the_link() -> None:
    email = mail.verification_email(
        name="Avery Chen", url="http://x/verify?token=a&b", ttl_minutes=2880
    )
    assert email.subject == "Confirm your email for Parley"
    assert "Hi Avery," in email.text
    assert "http://x/verify?token=a&b" in email.text
    assert "2 days" in email.text
    assert "token=a&amp;b" in email.html  # escaped in HTML
    assert "—" not in email.text + email.html  # no em dashes in copy


def test_reset_email_says_how_long_the_link_lasts() -> None:
    email = mail.reset_email(name="", url="http://x/reset?token=t", ttl_minutes=60)
    assert "Hi there," in email.text
    assert "1 hour" in email.text
    assert "signs you out everywhere else" in email.text


async def test_send_account_mail_reports_failure_without_raising(
    outbox: mail.MemoryMailer,
) -> None:
    email = mail.reset_email(name="A", url="u", ttl_minutes=60)
    assert await mail.send_account_mail(to="a@b.co", email=email)
    assert outbox.sent == [("a@b.co", email)]
    outbox.fail = True
    assert not await mail.send_account_mail(to="a@b.co", email=email)


def test_configured_mailer_is_smtp_without_a_resend_key() -> None:
    mail.use_mailer(None)
    assert isinstance(mail.get_mailer(), mail.SmtpMailer)


async def test_smtp_mailer_sends_multipart(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[EmailMessage] = []

    class FakeSMTP:
        def __init__(self, host: str, port: int, timeout: int) -> None:
            assert (host, port) == ("localhost", 8305)

        def __enter__(self) -> "FakeSMTP":
            return self

        def __exit__(self, *args: Any) -> None:
            pass

        def send_message(self, msg: EmailMessage) -> None:
            sent.append(msg)

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    email = mail.reset_email(name="A", url="u", ttl_minutes=60)
    await mail.SmtpMailer("localhost", 8305, "Parley <hello@parley.local>").send(
        to="a@b.co", email=email
    )
    assert sent[0]["To"] == "a@b.co"
    assert sent[0].is_multipart()


@respx.mock
async def test_resend_returns_the_message_id() -> None:
    route = respx.post("https://api.resend.com/emails").mock(
        return_value=httpx.Response(200, json={"id": "re_123"})
    )
    message_id = await Resend("key").send(sender="s", to="t@x.co", subject="S", html="h", text="t")
    assert message_id == "re_123"
    assert route.calls[0].request.headers["Authorization"] == "Bearer key"


@respx.mock
async def test_resend_raises_on_refusal() -> None:
    respx.post("https://api.resend.com/emails").mock(
        return_value=httpx.Response(422, json={"message": "bad from"})
    )
    with pytest.raises(ResendError, match="422"):
        await Resend("key").send(sender="s", to="t@x.co", subject="S", html="h", text="t")
