"""Check that the API's Neon Auth provider still works against the `dev` branch.

The API talks to Neon Auth (Better Auth, run by Neon) itself, through `app.identity.Neon`
(`.docs/neon-auth-plan.md`). Better Auth's endpoints aren't a published contract, so this script
drives that provider through everything the routes ask of it, on a throwaway address: sign-up,
the unverified and wrong-password answers the sign-up route tells apart, verifying by code,
password and code sign-in, a password reset, reading and renewing a session, the JWT checked with
`app.auth.verify_token`, starting Google, sign-out, and deleting the user the way
`DELETE /api/me` does. Run it after Neon upgrades, or after changing `app/identity.py`:

    make neon-check            (or: cd api && uv run python ../scripts/neon_auth_check.py)
    make neon-check ARGS="--json /some/path.json"

Where the provider has no method for a step, the script does it itself: it follows Google's
init URL with plain httpx (the browser's leg), and it reads and edits `neon_auth` rows on the
branch to read codes, age sessions and delete the user (the route's fallback).

How it reads the emailed codes without an inbox: Neon stores each code in
`neon_auth.verification` as `base64url(sha256(code))` (unpadded) plus `:<attempts>`, so the
script overwrites a fresh row's hash with the hash of a code it chose, keeping the attempts
suffix. That needs the dev branch's connection string, which comes from
`neon connection-string dev` (or `NEON_AUTH_CHECK_DSN`) and is never printed.

Only `dev` is touched: the project and branch are fixed below, the provider's origin is
`http://parley.localhost` (trusted on `dev`), and the addresses are fresh ones on example.com
that the script deletes at the end. Session tokens, JWTs, passwords and the connection string are
never printed.

Neon calls need network access, so run it outside any sandbox. The exit status is 1 when any
check fails. Whether a reset ends older sessions depends on a Neon Auth setting (plan section 5),
so it's reported as a note rather than a check.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

import asyncpg
import httpx

PROJECT = "patient-mode-21167986"
ORG = "org-square-breeze-14805789"
BRANCH = "dev"
ORIGIN = "http://parley.localhost"
CALLBACK = f"{ORIGIN}/api/auth/google/callback?state=neon-check"
TIMEOUT = 20.0
API_DIR = Path(__file__).resolve().parents[1] / "api"


# --- setup ------------------------------------------------------------------------------------


def neon_cli() -> str:
    found = shutil.which("neon") or shutil.which("neonctl")
    if found is None:
        sys.exit("neon_auth_check: the neon CLI isn't on PATH")
    return found


def neon(*args: str) -> str:
    out = subprocess.run(
        [neon_cli(), *args, "--project-id", PROJECT, "--org-id", ORG],
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode != 0:
        # stderr from the CLI carries no secrets; stdout might, so it's never echoed.
        sys.exit(f"neon_auth_check: `neon {args[0]}` failed: {out.stderr.strip()[:300]}")
    return out.stdout.strip()


def auth_base_url() -> str:
    status = json.loads(neon("neon-auth", "status", "--branch", BRANCH, "--output", "json"))
    url = status.get("base_url")
    if not isinstance(url, str) or not url.startswith("https://"):
        sys.exit("neon_auth_check: `neon neon-auth status` gave no base_url")
    return url.rstrip("/")


def dsn() -> str:
    return os.environ.get("NEON_AUTH_CHECK_DSN") or neon("connection-string", BRANCH)


def load_api(base: str) -> None:
    """Make the API's modules importable, with settings that point `verify_token` at this
    branch. The environment wins over the repository's .env, so a developer's own settings
    can't send the check somewhere else."""
    os.environ["NEON_AUTH_URL"] = base
    os.environ["APP_URL"] = ORIGIN
    os.environ["AUTH_STAND_IN"] = "false"
    os.environ["ENVIRONMENT"] = "local"
    sys.path.insert(0, str(API_DIR))


def code_hash(code: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(code.encode()).digest()).decode().rstrip("=")


def session_row_token(cookie_value: str) -> str:
    """`parley_session` holds `<token>.<signature>`, URL-encoded; the session row stores
    `<token>`."""
    return unquote(cookie_value).split(".")[0]


# --- the report ---------------------------------------------------------------------------------


@dataclass
class Report:
    base_url: str
    email: str
    notes: list[str] = field(default_factory=list)
    checks: list[tuple[str, bool, str]] = field(default_factory=list)

    def note(self, text: str) -> None:
        self.notes.append(text)
        print(f"  note: {text}")

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.checks.append((name, ok, detail))
        print(f"  {'PASS' if ok else 'FAIL'} {name}" + (f": {detail}" if detail else ""))
        return ok


THROTTLE_WAIT = 10  # seconds; Neon's sign-in limit counts calls over a ten-second window
THROTTLE_TRIES = 6


async def outcome[**P, T](
    call: Callable[P, Awaitable[T]], *args: P.args, **kwargs: P.kwargs
) -> tuple[T | None, Exception | None]:
    """The call's result, or what it raised, never re-raised so one failing step doesn't end
    the walk. Only the exception's type is ever printed.

    Neon rate-limits `sign-in/email` per IP, and the walk signs in more often in a minute than
    any one person would, so `Throttled` waits and tries again rather than failing a check."""
    from app.identity import Throttled

    for attempt in range(THROTTLE_TRIES):
        try:
            return await call(*args, **kwargs), None
        except Throttled as e:
            if attempt == THROTTLE_TRIES - 1:
                return None, e
            print(f"  (Neon throttled {getattr(call, '__name__', 'a call')}; waiting)")
            await asyncio.sleep(THROTTLE_WAIT)
        except Exception as e:  # reported as a failed check
            return None, e
    raise AssertionError("unreachable")


def named(error: Exception | None) -> str:
    return "no error" if error is None else type(error).__name__


# --- the codes ----------------------------------------------------------------------------------


class Codes:
    """Reads the dev branch's `neon_auth.verification` and swaps a code's hash for a known one."""

    def __init__(self, conn: asyncpg.Connection, report: Report) -> None:
        self.conn = conn
        self.report = report

    async def count(self, kind: str, email: str) -> int:
        n: int = await self.conn.fetchval(
            "select count(*) from neon_auth.verification where identifier = $1",
            f"{kind}-otp-{email}",
        )
        return n

    async def plant(self, kind: str, email: str, code: str, since: datetime) -> bool:
        """Wait for the newest `kind` row made after `since`, then make its code `code`."""
        for _ in range(30):
            row = await self.conn.fetchrow(
                "select id, value from neon_auth.verification "
                'where identifier = $1 and "createdAt" >= $2 order by "createdAt" desc limit 1',
                f"{kind}-otp-{email}",
                since,
            )
            if row is not None:
                _hash, sep, attempts = str(row["value"]).rpartition(":")
                await self.conn.execute(
                    "update neon_auth.verification set value = $1 where id = $2",
                    f"{code_hash(code)}{sep}{attempts}" if sep else code_hash(code),
                    row["id"],
                )
                return True
            await asyncio.sleep(1)
        self.report.note(f"no `{kind}` code for the address appeared within 30s")
        return False


async def db_now(conn: asyncpg.Connection) -> datetime:
    """The database's clock, a second back, so `createdAt` comparisons don't depend on this
    machine's."""
    value: datetime = await conn.fetchval("select now()")
    return value - timedelta(seconds=1)


# --- the walk -----------------------------------------------------------------------------------


async def walk(base: str, conn: asyncpg.Connection, report: Report) -> None:
    from app import auth
    from app.identity import (
        CodeExpired,
        EmailNotVerified,
        GoogleFailed,
        Neon,
        NewSession,
        TooManyAttempts,
        Unavailable,
        WrongCode,
        WrongPassword,
    )
    from app.settings import get_settings

    get_settings.cache_clear()
    auth.reset_jwks()

    neon_ = Neon(base, ORIGIN, timeout=TIMEOUT)
    email = report.email
    pw1 = "Pc-" + uuid.uuid4().hex
    pw2 = "Pc-" + uuid.uuid4().hex
    # An address with no account; never a superstring of `email`, so lookups can't mix them.
    stranger = f"parley-stranger-{uuid.uuid4().hex[:10]}@example.com"
    codes = Codes(conn, report)
    kept: NewSession | None = None

    async def users(address: str) -> int:
        n: int = await conn.fetchval(
            'select count(*) from neon_auth."user" where email = $1', address
        )
        return n

    def opened(new: NewSession | None) -> bool:
        """A session the API can hold: the signed cookie value, expiring about 7 days on."""
        if new is None:
            return False
        days = (new.expires_at - datetime.now(UTC)).total_seconds() / 86400
        return "." in unquote(new.token) and 6.9 < days <= 7.01

    try:
        # 1. Sign up, and what the sign-up route asks before and after.
        print("\n== sign up ==")
        _, err = await outcome(neon_.sign_in, email, pw1)
        report.check(
            "sign_in on an unknown address raises WrongPassword",
            isinstance(err, WrongPassword),
            named(err),
        )
        since = await db_now(conn)
        _, err = await outcome(neon_.sign_up, "Parley Check", email, pw1)
        report.check("sign_up on a new address succeeds", err is None, named(err))
        report.check("sign_up created one account", await users(email) == 1)
        planted = await codes.plant("email-verification", email, "111111", since)
        report.check("sign_up emailed an email-verification code", planted)

        _, err = await outcome(neon_.sign_in, email, pw1)
        report.check(
            "sign_in, unverified with the right password, raises EmailNotVerified",
            isinstance(err, EmailNotVerified),
            named(err),
        )
        _, err = await outcome(neon_.sign_in, email, pw2)
        report.check(
            "sign_in, unverified with a wrong password, raises WrongPassword",
            isinstance(err, WrongPassword),
            named(err),
        )
        before = await codes.count("email-verification", email)
        _, err = await outcome(neon_.sign_up, "Parley Check", email, pw2)
        report.check(
            "sign_up again on an existing address succeeds and changes nothing",
            err is None
            and await users(email) == 1
            and await codes.count("email-verification", email) == before,
            named(err),
        )

        # 2. Verify by code: a wrong one, then the right one.
        print("\n== verify ==")
        since = await db_now(conn)
        _, err = await outcome(neon_.send_code, email, "email-verification")
        report.check("send_code email-verification succeeds", err is None, named(err))
        await codes.plant("email-verification", email, "111111", since)
        _, err = await outcome(neon_.verify_email, email, "999999")
        report.check(
            "verify_email with a wrong code raises WrongCode",
            isinstance(err, WrongCode),
            named(err),
        )
        verified, err = await outcome(neon_.verify_email, email, "111111")
        report.check("verify_email opens a session", opened(verified), named(err))

        # 3. The session and its JWT, checked the way every request is.
        print("\n== session ==")
        user_id: str | None = await conn.fetchval(
            'select id::text from neon_auth."user" where email = $1', email
        )
        if verified is not None:
            state, err = await outcome(neon_.session, verified.token)
            report.check("session reads a live session", state is not None, named(err))
            if state is not None:
                claims, err = await outcome(auth.verify_token, state.jwt)
                report.check(
                    "app.auth.verify_token accepts the session's JWT",
                    claims is not None and claims.sub == user_id and claims.email == email,
                    named(err),
                )
            _, err = await outcome(neon_.sign_out, verified.token)
            report.check("sign_out succeeds", err is None, named(err))
            state, err = await outcome(neon_.session, verified.token)
            report.check(
                "session after sign_out answers None", state is None and err is None, named(err)
            )

        # 4. Password sign-in, and what's refused.
        print("\n== password sign-in ==")
        kept, err = await outcome(neon_.sign_in, email, pw1)
        report.check("sign_in with the password opens a session", opened(kept), named(err))
        _, wrong = await outcome(neon_.sign_in, email, pw2)
        _, unknown = await outcome(neon_.sign_in, stranger, pw2)
        report.check(
            "a wrong password and an unknown address both raise WrongPassword",
            isinstance(wrong, WrongPassword) and isinstance(unknown, WrongPassword),
            f"{named(wrong)} / {named(unknown)}",
        )
        _, err = await outcome(Neon(base, "https://evil.example").sign_in, email, pw1)
        report.check(
            "an untrusted origin raises Unavailable", isinstance(err, Unavailable), named(err)
        )
        # The sign-up route on a verified address with another password: sign_in refuses, sign_up
        # changes nothing, and sign_in refuses again, so the route answers `sign-in`.
        _, err = await outcome(neon_.sign_up, "Parley Check", email, pw2)
        _, again = await outcome(neon_.sign_in, email, pw2)
        report.check(
            "sign_up on a verified address leaves its password alone",
            err is None and isinstance(again, WrongPassword),
            f"{named(err)} / {named(again)}",
        )

        # 5. Sign in by code, and the codes for an address with no account.
        print("\n== code sign-in ==")
        since = await db_now(conn)
        _, err = await outcome(neon_.send_code, email, "sign-in")
        report.check("send_code sign-in succeeds", err is None, named(err))
        await codes.plant("sign-in", email, "222222", since)
        by_code, err = await outcome(neon_.sign_in_with_code, email, "222222")
        report.check("sign_in_with_code opens a session", opened(by_code), named(err))
        if by_code is not None:
            await outcome(neon_.sign_out, by_code.token)

        _, e1 = await outcome(neon_.send_code, stranger, "sign-in")
        _, e2 = await outcome(neon_.send_code, stranger, "forget-password")
        report.check(
            "send_code answers the same for an address with no account",
            e1 is None and e2 is None,
            f"{named(e1)} / {named(e2)}",
        )
        since = await db_now(conn)
        await outcome(neon_.send_code, stranger, "sign-in")
        if await codes.plant("sign-in", stranger, "444444", since):
            errors = [
                (await outcome(neon_.sign_in_with_code, stranger, "000000"))[1] for _ in range(4)
            ]
            report.check(
                "three wrong codes raise WrongCode, the fourth TooManyAttempts",
                all(isinstance(e, WrongCode) for e in errors[:3])
                and isinstance(errors[3], TooManyAttempts),
                ", ".join(named(e) for e in errors),
            )
            _, err = await outcome(neon_.sign_in_with_code, stranger, "444444")
            report.check(
                "a spent code is refused",
                isinstance(err, (WrongCode, CodeExpired, TooManyAttempts)),
                named(err),
            )
            since = await db_now(conn)
            await outcome(neon_.send_code, stranger, "sign-in")
            await codes.plant("sign-in", stranger, "444444", since)
            made, err = await outcome(neon_.sign_in_with_code, stranger, "444444")
            if made is not None:
                created = "creates" if await users(stranger) else "creates no"
                report.note(f"code sign-in on an address with no account {created} account")
                await outcome(neon_.sign_out, made.token)
            else:
                report.note(f"code sign-in on an address with no account raises {named(err)}")

        # 6. Password reset.
        print("\n== password reset ==")
        since = await db_now(conn)
        _, err = await outcome(neon_.send_code, email, "forget-password")
        report.check("send_code forget-password succeeds", err is None, named(err))
        await codes.plant("forget-password", email, "333333", since)
        _, err = await outcome(neon_.reset_password, email, "999999", pw2)
        report.check(
            "reset_password with a wrong code raises WrongCode",
            isinstance(err, WrongCode),
            named(err),
        )
        _, err = await outcome(neon_.reset_password, email, "333333", pw2)
        report.check("reset_password sets the new password", err is None, named(err))
        if kept is not None:
            state, err = await outcome(neon_.session, kept.token)
            report.note(
                "a session opened before the reset "
                + ("still answers" if state is not None else f"ended ({named(err)})")
                + "; it should end once `revoke sessions on password reset` is on (section 5)"
            )
        _, err = await outcome(neon_.sign_in, email, pw1)
        report.check(
            "the old password raises WrongPassword", isinstance(err, WrongPassword), named(err)
        )
        latest, err = await outcome(neon_.sign_in, email, pw2)
        report.check("the new password opens a session", opened(latest), named(err))

        # 7. Renewal: Neon moves the expiry once more than a day of the seven has gone.
        print("\n== renewal ==")
        if latest is not None:
            row = session_row_token(latest.token)
            for used, renews in (("23 hours", False), ("25 hours", True)):
                await conn.execute(
                    "update neon_auth.session set \"expiresAt\" = now() + interval '7 days' "
                    f"- interval '{used}' where token = $1",
                    row,
                )
                state, err = await outcome(neon_.session, latest.token)
                days = (
                    (state.expires_at - datetime.now(UTC)).total_seconds() / 86400
                    if state is not None
                    else 0.0
                )
                report.check(
                    f"session with {used} used " + ("renews" if renews else "doesn't renew"),
                    state is not None
                    and state.renewed is renews
                    and (days > 6.99 if renews else 5.9 < days < 6.1),
                    f"{named(err)}, renewed {state.renewed if state else None}, "
                    f"{days:.2f} days left",
                )

        # 8. Google: the provider's start, then the browser's leg to Google.
        print("\n== google ==")
        started, err = await outcome(neon_.google_start, CALLBACK)
        report.check(
            "google_start answers an https URL and a challenge", started is not None, named(err)
        )
        if started is not None:
            parts = urlsplit(started.url)
            async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False) as client:
                resp = await client.get(started.url)
            to = urlsplit(resp.headers.get("location", ""))
            query = dict(parse_qsl(to.query))
            report.check(
                "the init URL sends a browser with no cookies to Google, with PKCE",
                resp.status_code == 302
                and to.netloc == "accounts.google.com"
                and "code_challenge" in query
                and set(query.get("scope", "").split()) >= {"openid", "email", "profile"},
                f"{parts.netloc}{parts.path} answers {resp.status_code} to {to.netloc}{to.path}",
            )
            report.note(f"Google redirect_uri {query.get('redirect_uri')}")
            _, err = await outcome(neon_.google_finish, "not-a-verifier", started.challenge)
            report.check(
                "google_finish with a stale verifier raises GoogleFailed",
                isinstance(err, GoogleFailed),
                named(err),
            )

        # 9. Delete the account the way `DELETE /api/me` does.
        print("\n== delete ==")
        if latest is not None and user_id is not None:
            deleted, err = await outcome(neon_.delete_user, latest.token, user_id)
            report.note(
                "delete_user "
                + (f"answers {deleted}" if err is None else f"raises {named(err)}")
                + ('; the route falls back to the row in neon_auth."user"' if not deleted else "")
            )
            if not deleted:
                await conn.execute('delete from neon_auth."user" where id::text = $1', user_id)
            state, err = await outcome(neon_.session, latest.token)
            report.check(
                "after deleting the account its session answers None",
                state is None and err is None,
                named(err),
            )
    finally:
        for address in (email, stranger):
            await conn.execute('delete from neon_auth."user" where email = $1', address)
            await conn.execute(
                "delete from neon_auth.verification where identifier like $1", f"%-otp-{address}"
            )
        left = await conn.fetchval(
            'select (select count(*) from neon_auth."user" where email = any($1::text[]))'
            " + (select count(*) from neon_auth.session s where not exists"
            '    (select 1 from neon_auth."user" u where u.id = s."userId"))'
            " + (select count(*) from neon_auth.account a where not exists"
            '    (select 1 from neon_auth."user" u where u.id = a."userId"))',
            [email, stranger],
        )
        report.check("the throwaway accounts are gone", left == 0, f"{left} rows left")


async def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--json", type=Path, help="write the checks and notes here as JSON")
    args = parser.parse_args()

    base = auth_base_url()
    load_api(base)
    email = f"parley-check-{int(time.time())}-{uuid.uuid4().hex[:6]}@example.com"
    report = Report(base_url=base, email=email)
    print(f"Neon Auth on `{BRANCH}`: {base}\naddress: {email}")
    conn = await asyncpg.connect(dsn())
    try:
        await walk(base, conn, report)
    finally:
        await conn.close()

    failed = [c for c in report.checks if not c[1]]
    print(f"\n{len(report.checks) - len(failed)} of {len(report.checks)} checks passed")
    if args.json:
        args.json.write_text(
            json.dumps(
                {
                    "base_url": base,
                    "email": email,
                    "notes": report.notes,
                    "checks": [{"name": n, "ok": o, "detail": d} for n, o, d in report.checks],
                },
                indent=2,
            )
        )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
