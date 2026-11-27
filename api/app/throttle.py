"""Throttles on the anonymous auth routes, per IP and per address. Ported from Sourcewell's
`api/limits.py`.

- **Per IP:** how often one client may call sign-up, sign-in, or the routes that send mail.
- **Per address:** how often any client may cause mail to one address, so the reset and
  resend-verification routes can't be used to flood someone's inbox.

The account lockout (five failed sign-ins lock an address for 15 minutes) is separate and lives
in `app.auth`: it's derived from `login.failed` log rows, so it holds across processes.

These counters are in process memory. That's correct for the single API process the plan
runs; more than one process would need a shared store.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256

from fastapi import HTTPException, Request

from app.settings import get_settings

_BUCKETS: dict[tuple[str, str], tuple[float, int]] = {}
_MAX_BUCKETS = 10_000


def reset() -> None:
    """Forget every counter (tests)."""
    _BUCKETS.clear()


def _consume(scope: str, key: str, *, limit: int, window: float, now: float) -> float:
    """Count one hit. Returns the seconds to wait when the limit is spent, else 0."""
    start, count = _BUCKETS.get((scope, key), (now, 0))
    if now - start >= window:
        start, count = now, 0
    count += 1
    if len(_BUCKETS) >= _MAX_BUCKETS and (scope, key) not in _BUCKETS:
        _BUCKETS.clear()  # crude, but a spray of distinct keys can't grow this without limit
    _BUCKETS[(scope, key)] = (start, count)
    return 0.0 if count <= limit else start + window - now


def too_many(retry_after: float) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail={
            "code": "too_many_requests",
            "message": "Too many attempts. Please wait a few minutes and try again.",
        },
        headers={"Retry-After": str(int(retry_after) + 1)},
    )


@dataclass(frozen=True)
class PerIp:
    """FastAPI dependency: at most `limit` calls per `window` seconds from one client IP."""

    scope: str
    limit: int
    window: float
    clock: Callable[[], float] = time.monotonic

    async def __call__(self, request: Request) -> None:
        if not get_settings().auth_throttles:
            return
        ip = request.client.host if request.client else "unknown"
        wait = _consume(self.scope, ip, limit=self.limit, window=self.window, now=self.clock())
        if wait:
            raise too_many(wait)


def per_address(scope: str, email: str, *, limit: int = 1, window: float = 60.0) -> None:
    """At most `limit` messages to one address per `window` seconds, whoever asks. Safe to
    answer with a 429: the caller already knows the address, so it reveals nothing about
    whether an account exists."""
    if not get_settings().auth_throttles:
        return
    key = sha256(email.strip().lower().encode()).hexdigest()  # no plain addresses in memory
    wait = _consume(scope, key, limit=limit, window=window, now=time.monotonic())
    if wait:
        raise too_many(wait)


signup_limit = PerIp("signup", limit=10, window=3600)
login_limit = PerIp("login", limit=30, window=300)
mail_limit = PerIp("mail", limit=10, window=3600)
