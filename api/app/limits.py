"""Rate limits on the sign-in routes (`.docs/neon-auth-plan.md`, section 4, "Limits").

Sign-up, verify, sign-in, both code routes, reset and starting Google each count one attempt
against the caller's IP (300 per 15 minutes) and, where there is one, against the address
(20 per 15 minutes), the same shape as Cellwise's. Past either, the route answers 429 with
`Retry-After` before Neon is asked. Neon's own limits apply behind these, and they see every
request coming from the API's one address, so ours have to be the ones that bite first.

Every attempt counts, not only failures: a code route answers the same whether or not the
address has an account, so there's no failure to count. The windows are fixed (they start at
the first attempt) and held in memory, which is right for one API instance; more instances
would need them in Postgres.

The IP is the connection's peer, or the header `CLIENT_IP_HEADER` names when it's set. Never
X-Forwarded-For: Render's edge appends to whatever the caller sent, so its left end is the
caller's to choose, and keying on it would give every forged request a fresh window. That's
also why uvicorn doesn't run with `--forwarded-allow-ips='*'` (`api/Dockerfile`). On Render the
header is Cloudflare's `CF-Connecting-IP`, which the edge overwrites (`render.yaml`).
"""

import time
from dataclasses import dataclass

from fastapi import Request

from app.errors import problem
from app.settings import get_settings

WINDOW_SECONDS = 15 * 60
PER_IP = 300
PER_ADDRESS = 20
MAX_KEYS = 100_000


@dataclass
class _Count:
    started: float
    hits: int


class Window:
    """At most `limit` hits per key in each `seconds`-long window."""

    def __init__(self, limit: int, seconds: float = WINDOW_SECONDS) -> None:
        self.limit = limit
        self.seconds = seconds
        self._counts: dict[str, _Count] = {}

    def hit(self, key: str) -> float | None:
        """Count one attempt. Returns the seconds to wait when it's over the limit, else None."""
        now = time.monotonic()
        if len(self._counts) > MAX_KEYS:
            self._counts = {k: c for k, c in self._counts.items() if now - c.started < self.seconds}
        count = self._counts.get(key)
        if count is None or now - count.started >= self.seconds:
            count = _Count(started=now, hits=0)
            self._counts[key] = count
        count.hits += 1
        if count.hits > self.limit:
            return max(1.0, self.seconds - (now - count.started))
        return None

    def clear(self) -> None:
        self._counts.clear()


by_ip = Window(PER_IP)
by_address = Window(PER_ADDRESS)


def client_ip(request: Request) -> str:
    """The caller's address: the trusted header when one is configured and present, else the
    connection's peer."""
    header = get_settings().client_ip_header
    if header:
        value = request.headers.get(header, "").strip()
        if value:
            return value
    return request.client.host if request.client else "unknown"


def check(request: Request, email: str | None = None) -> None:
    """Count this attempt, or answer 429 when the IP or the address is over its limit."""
    waits = [by_ip.hit(client_ip(request))]
    if email is not None:
        waits.append(by_address.hit(email.strip().lower()))
    wait = max((w for w in waits if w is not None), default=None)
    if wait is not None:
        raise problem(
            429,
            "rate_limited",
            "Too many attempts. Please wait a few minutes and try again.",
            headers={"Retry-After": str(int(wait))},
        )


def reset() -> None:
    """Forget every count (tests)."""
    by_ip.clear()
    by_address.clear()
