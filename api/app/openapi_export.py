"""Write the OpenAPI schema to a file without running a server.

Usage: `uv run python -m app.openapi_export <path>` (stdout when no path is given). `make gen-api`
writes `web/openapi.json` this way and then runs `openapi-typescript` in `web/` to regenerate
`web/src/lib/api/schema.d.ts`. CI repeats both steps and fails if the generated file changed.
"""

import json
import sys

from app.main import create_app


def render() -> str:
    return json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n"


def main() -> None:
    payload = render()
    if len(sys.argv) > 1:
        with open(sys.argv[1], "w", encoding="utf-8") as f:
            f.write(payload)
    else:
        sys.stdout.write(payload)


if __name__ == "__main__":
    main()
