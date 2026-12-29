"""Codes and cleanup for the hosted smoke test (`make hosted-check`, `.docs/testing.md`,
"Hosted smoke"), against Neon Auth on the `main` branch.

The hosted check signs up a throwaway address on example.com through the deployed app's own
screens. Nobody can read that inbox, so this script does what `make neon-check` does on `dev`:
Neon stores each emailed code in `neon_auth.verification` as `base64url(sha256(code))` plus
`:<attempts>`, and `plant` overwrites the newest row for the address with the hash of a code the
spec chose, keeping the attempts suffix. `cleanup` removes the address's auth user and codes, in
case the spec stopped before Delete account did it (Parley's own rows go with Delete account; if
that never ran, `cleanup` says so, and the rows stay on the hosted database until the account's
user row is deleted there).

Only the hosted check's own addresses are touched: the address must be on example.com and start
with `hosted-check.`. The project, org and branch are fixed, and the connection string comes
from `neon connection-string main` (or `HOSTED_CHECK_DSN`) and is never printed.

    cd api && uv run python ../scripts/hosted_code.py plant hosted-check.x@example.com 424242
    cd api && uv run python ../scripts/hosted_code.py cleanup hosted-check.x@example.com
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

import asyncpg

sys.path.insert(0, str(Path(__file__).resolve().parent))
from neon_auth_check import code_hash, neon

BRANCH = "main"
PREFIX = "hosted-check."
DOMAIN = "@example.com"
WAIT_SECONDS = 30


def dsn() -> str:
    return os.environ.get("HOSTED_CHECK_DSN") or neon("connection-string", BRANCH)


def checked(email: str) -> str:
    address = email.strip().lower()
    if not (address.startswith(PREFIX) and address.endswith(DOMAIN)):
        sys.exit(f"hosted_code: only {PREFIX}*{DOMAIN} addresses, the check's own, are touched")
    return address


async def plant(email: str, code: str) -> int:
    """Wait for the address's newest code and make it `code`. Any kind of code (sign-up
    verification or sign-in) counts: the address is new, so every row is the check's."""
    if not (code.isdigit() and len(code) == 6):
        sys.exit("hosted_code: the code is six digits")
    conn = await asyncpg.connect(dsn())
    try:
        for _ in range(WAIT_SECONDS):
            row = await conn.fetchrow(
                "select id, value from neon_auth.verification where identifier like $1 "
                'order by "createdAt" desc limit 1',
                f"%-otp-{email}",
            )
            if row is not None:
                _hash, sep, attempts = str(row["value"]).rpartition(":")
                await conn.execute(
                    "update neon_auth.verification set value = $1 where id = $2",
                    f"{code_hash(code)}{sep}{attempts}" if sep else code_hash(code),
                    row["id"],
                )
                sys.stdout.write("planted\n")
                return 0
            await asyncio.sleep(1)
    finally:
        await conn.close()
    sys.stderr.write(f"hosted_code: no code for the address appeared within {WAIT_SECONDS}s\n")
    return 1


async def cleanup(email: str) -> int:
    conn = await asyncpg.connect(dsn())
    try:
        users = await conn.fetchval('select count(*) from neon_auth."user" where email = $1', email)
        await conn.execute('delete from neon_auth."user" where email = $1', email)
        await conn.execute(
            "delete from neon_auth.verification where identifier like $1", f"%-otp-{email}"
        )
    finally:
        await conn.close()
    sys.stdout.write("removed a leftover auth user\n" if users else "nothing left over\n")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plant", help="make the address's newest emailed code CODE")
    p.add_argument("email")
    p.add_argument("code")
    c = sub.add_parser("cleanup", help="remove the address's auth user and codes")
    c.add_argument("email")
    args = parser.parse_args()
    email = checked(args.email)
    if args.command == "plant":
        return asyncio.run(plant(email, args.code))
    return asyncio.run(cleanup(email))


if __name__ == "__main__":
    sys.exit(main())
