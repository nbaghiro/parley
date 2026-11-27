"""Resend: account mail over HTTPS. Ported from Sourcewell's `ext/resend.py`.

Used when `RESEND_API_KEY` is set. Without a key, `app.mail` sends over SMTP to Mailpit instead,
so sign-up works offline in development.
"""

import httpx

BASE_URL = "https://api.resend.com"
TIMEOUT_SECONDS = 20.0


class ResendError(Exception):
    """Resend refused the message or couldn't be reached."""


class Resend:
    def __init__(self, api_key: str, *, base_url: str = BASE_URL) -> None:
        self._key = api_key
        self._base = base_url

    async def send(self, *, sender: str, to: str, subject: str, html: str, text: str) -> str:
        """Send one message and return Resend's id for it."""
        payload = {"from": sender, "to": [to], "subject": subject, "html": html, "text": text}
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
                resp = await client.post(
                    f"{self._base}/emails",
                    json=payload,
                    headers={"Authorization": f"Bearer {self._key}"},
                )
        except httpx.HTTPError as e:
            raise ResendError(f"Resend couldn't be reached: {e}") from e
        if resp.status_code >= 400:
            raise ResendError(f"Resend answered {resp.status_code}: {resp.text[:200]}")
        body = resp.json()
        message_id = body.get("id") if isinstance(body, dict) else None
        if not isinstance(message_id, str):
            raise ResendError("Resend accepted the message but returned no id")
        return message_id
