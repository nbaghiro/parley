"""The live suite's People Data Labs budget check: `make e2e-live` runs it before it starts.

The free plan has 100 search credits a month and a live journey spends up to 10, so a few runs
in a week can use up what a recruiter's own testing needed. This asks PDL how many credits the
key has left in each pool (`PDLProvider.credits`, which bills nothing) and refuses when the
search pool, or the enrichment pool the Sourcer's `enrich_profile` draws on, is below the floor.

Usage (from `api/`):

    uv run python -m app.pdl_credits                  # refuse below 20
    uv run python -m app.pdl_credits --at-least 30

Prints what's left and exits 0, or says why it refuses and exits 1. The key comes from
`PDL_API_KEY` in the environment or the repository's `.env`, and is never printed.
"""

import argparse
import asyncio
import sys

from app.providers.pdl import POOLS, PDLProvider
from app.providers.people import ProviderError

# Twice what one live journey can spend, so a run never starts on the last of the month.
FLOOR = 20


def verdict(left: dict[str, int], floor: int) -> tuple[bool, str]:
    """Whether the live suite may run on these balances, and the line that says so."""
    summary = ", ".join(f"{left[p]} {p}" for p in POOLS if p in left)
    low = [p for p in POOLS if left.get(p, 0) < floor]
    if low:
        return False, (
            f"People Data Labs has {summary} credits left this month, under the {floor} the "
            f"live suite keeps in reserve ({', '.join(low)}), so it won't run until the "
            "credits renew."
        )
    return True, f"People Data Labs has {summary} credits left this month."


async def check(api_key: str, floor: int) -> tuple[bool, str]:
    if not api_key:
        return False, "PDL_API_KEY isn't set, so the credits can't be checked."
    try:
        left = await PDLProvider(api_key).credits()
    except ProviderError as e:
        return False, f"Couldn't read the credits left: {e}."
    return verdict(left, floor)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="pdl_credits", description=__doc__.splitlines()[0])
    parser.add_argument("--at-least", type=int, default=FLOOR, dest="floor")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    from app.settings import get_settings

    ok, line = asyncio.run(check(get_settings().pdl_api_key, args.floor))
    print(line, file=sys.stdout if ok else sys.stderr)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
