"""Account mail: email verification and password reset.

This is mail from Parley to the recruiter. Outreach to candidates goes from the recruiter's own
Gmail and lives elsewhere (M4).

Delivery goes through Resend when `RESEND_API_KEY` is set and over SMTP otherwise, which in
development is Mailpit on port 8305 (its inbox is at http://localhost:8304). Tests install a
`MemoryMailer` with `use_mailer`, so nothing leaves the process.

Templates are table-based with inline styles, because email clients don't support CSS
variables or most modern layout. The colours are the light theme's tokens (plan section 3.1).
Every message has an HTML part and a plain-text part.
"""

import asyncio
import logging
import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage
from html import escape
from typing import Protocol

from app.providers.resend import Resend
from app.settings import get_settings

log = logging.getLogger("parley.mail")

BG = "#f8f8f7"
CARD = "#ffffff"
INK = "#1b1b1a"
MUTE = "#6b6b68"
LINE = "#e9e9e6"
FONT = "Geist, -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"


@dataclass(frozen=True)
class Email:
    subject: str
    html: str
    text: str


# --- templates -------------------------------------------------------------------------------


def _first_name(name: str) -> str:
    return name.strip().split(" ")[0] if name.strip() else "there"


def _duration(minutes: int) -> str:
    if minutes % (60 * 24) == 0 and minutes >= 60 * 48:
        return f"{minutes // (60 * 24)} days"
    if minutes % 60 == 0:
        hours = minutes // 60
        return f"{hours} hour" + ("" if hours == 1 else "s")
    return f"{minutes} minutes"


def _render(*, greeting: str, paragraphs: list[str], button: str, url: str, note: str) -> str:
    body = "".join(
        f'<p style="margin:0 0 16px; font-size:15px; line-height:1.6; color:{INK};">{escape(p)}</p>'
        for p in paragraphs
    )
    return f"""\
<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light"><title>Parley</title></head>
<body style="margin:0; padding:0; background-color:{BG};">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
       style="background-color:{BG}; padding:32px 16px;">
  <tr><td align="center">
    <table role="presentation" width="560" cellpadding="0" cellspacing="0" border="0"
           style="width:560px; max-width:100%; background-color:{CARD};
                  border:1px solid {LINE}; border-radius:12px;">
      <tr><td style="padding:28px 32px; font-family:{FONT};">
        <p style="margin:0 0 24px; font-size:16px; font-weight:600; color:{INK};">Parley</p>
        <p style="margin:0 0 16px; font-size:15px; line-height:1.6; color:{INK};">
          {escape(greeting)}</p>
        {body}
        <p style="margin:24px 0;">
          <a href="{escape(url, quote=True)}"
             style="display:inline-block; background-color:{INK}; color:#ffffff;
                    font-size:14px; font-weight:600; text-decoration:none;
                    padding:10px 18px; border-radius:8px;">{escape(button)}</a></p>
        <p style="margin:0 0 8px; font-size:13px; line-height:1.6; color:{MUTE};">
          If the button doesn't work, paste this link into your browser:</p>
        <p style="margin:0 0 16px; font-size:13px; line-height:1.6; color:{MUTE};
                  word-break:break-all;">{escape(url)}</p>
        <p style="margin:0; font-size:13px; line-height:1.6; color:{MUTE};">{escape(note)}</p>
      </td></tr>
    </table>
  </td></tr>
</table>
</body>
</html>
"""


def verification_email(*, name: str, url: str, ttl_minutes: int) -> Email:
    greeting = f"Hi {_first_name(name)},"
    paragraphs = [
        "Thanks for signing up for Parley. Please confirm your email address to finish "
        "setting up your account.",
    ]
    note = (
        f"The link works for {_duration(ttl_minutes)}. If you didn't sign up, you can ignore "
        "this email."
    )
    text = "\n\n".join([greeting, *paragraphs, f"Confirm your email: {url}", note]) + "\n"
    return Email(
        subject="Confirm your email for Parley",
        html=_render(
            greeting=greeting,
            paragraphs=paragraphs,
            button="Confirm email",
            url=url,
            note=note,
        ),
        text=text,
    )


def reset_email(*, name: str, url: str, ttl_minutes: int) -> Email:
    greeting = f"Hi {_first_name(name)},"
    paragraphs = [
        "Someone asked to reset the password for your Parley account. Use the link below to "
        "choose a new one. Resetting signs you out everywhere else.",
    ]
    note = (
        f"The link works for {_duration(ttl_minutes)} and only once. If you didn't ask for "
        "this, you can ignore this email and your password stays the same."
    )
    text = "\n\n".join([greeting, *paragraphs, f"Reset your password: {url}", note]) + "\n"
    return Email(
        subject="Reset your Parley password",
        html=_render(
            greeting=greeting,
            paragraphs=paragraphs,
            button="Choose a new password",
            url=url,
            note=note,
        ),
        text=text,
    )


# --- delivery --------------------------------------------------------------------------------


class Mailer(Protocol):
    async def send(self, *, to: str, email: Email) -> None: ...


class ResendMailer:
    def __init__(self, api_key: str, sender: str) -> None:
        self._resend = Resend(api_key)
        self._sender = sender

    async def send(self, *, to: str, email: Email) -> None:
        await self._resend.send(
            sender=self._sender, to=to, subject=email.subject, html=email.html, text=email.text
        )


class SmtpMailer:
    def __init__(self, host: str, port: int, sender: str) -> None:
        self._host, self._port, self._sender = host, port, sender

    def _send_sync(self, to: str, email: Email) -> None:
        msg = EmailMessage()
        msg["From"] = self._sender
        msg["To"] = to
        msg["Subject"] = email.subject
        msg.set_content(email.text)
        msg.add_alternative(email.html, subtype="html")
        with smtplib.SMTP(self._host, self._port, timeout=10) as smtp:
            smtp.send_message(msg)

    async def send(self, *, to: str, email: Email) -> None:
        await asyncio.to_thread(self._send_sync, to, email)


@dataclass
class MemoryMailer:
    """Keeps every message in `sent`, for tests."""

    sent: list[tuple[str, Email]] = field(default_factory=list)
    fail: bool = False

    async def send(self, *, to: str, email: Email) -> None:
        if self.fail:
            raise ConnectionError("mail is switched off for this test")
        self.sent.append((to, email))


_override: Mailer | None = None


def use_mailer(mailer: Mailer | None) -> None:
    """Route all account mail to `mailer` (tests); None restores the configured one."""
    global _override
    _override = mailer


def get_mailer() -> Mailer:
    if _override is not None:
        return _override
    s = get_settings()
    if s.resend_api_key:
        return ResendMailer(s.resend_api_key, s.mail_from)
    return SmtpMailer(s.smtp_host, s.smtp_port, s.mail_from)


async def send_account_mail(*, to: str, email: Email) -> bool:
    """Deliver one account email. Returns False when delivery failed; it never raises, so a mail
    outage can't turn a sign-up into a 500. The caller offers a resend instead."""
    try:
        await get_mailer().send(to=to, email=email)
    except Exception:
        log.exception("account mail failed: %s", email.subject)
        return False
    return True
