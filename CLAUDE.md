# Parley

Parley is a recruiting assistant for one recruiter working alone. It turns a job description
into a search plan, sources and scores people, writes outreach from the recruiter's Gmail and
handles replies, with the recruiter choosing how much it does without asking.

`README.md` covers running it, and `.docs/README.md` lists the design docs. The ones to read
before changing behaviour are `.docs/data-model.md` (the tables and the send checks),
`.docs/agent-runtime.md` (workflows, agents and tools) and `.docs/testing.md` (the test tiers).

## Layout

Each concept lives in one file, named after it. Look for the concept's file before adding a
new one, and put new code there.

- `api/app/` is the FastAPI app and the Temporal worker. Top-level modules are one concept
  each: `tables.py` (every table), `shapes.py` (the JSON shapes those tables hold), `checks.py`
  (the send checks), `sending.py`, `people.py` (people, never contact and retention),
  `searches.py`, `decisions.py`, `replies.py`, `mail.py`, `morning.py`, `imports.py`,
  `settings.py` and so on. `main.py` builds the app and maps errors to responses in one place.
- `api/app/routes/` holds one module per API area, and `api/app/cards/` one module per card
  type, with `base.py` for the card key and the shared model.
- `api/app/agents/` is the agent runtime: `engine.py` (the loop as a pure state machine),
  `runtime.py` (the driver, tools and run context), `roles.py` (each role's prompt and tools),
  `tools/` (the Planner's, Sourcer's and Writer's tools), the model adapters (`claude.py`,
  `gemini.py`, `fake.py`), and the single structured calls (`brief.py`, `scorer.py`,
  `classify.py`, `guard.py`, `summarise.py`).
- `api/app/workflows/` holds one module per Temporal workflow, and `api/app/activities/` the
  activities each one runs. `workflows/shared.py` holds the models they pass each other.
- `api/app/providers/` holds one module per outside service (People Data Labs, Findymail,
  MillionVerifier, Gmail, storage), plus the fakes the tests use (`fake_people.py`,
  `fake_outreach.py`).
- `api/tests/` is split by tier: `unit/`, `integration/`, `agents/`, `workflows/` and
  `migrations/`.
- `web/src/` is the React app: `screens/`, `cards/`, `thread/`, `ui/`, and `lib/` for logic
  shared between screens. `lib/api/schema.d.ts` is generated from the API (`make gen-api`).
  `web/e2e/` holds the Playwright specs.
- `scripts/` holds the dev, doctor, e2e and image scripts, `check_structure.py` and the
  pre-commit hook in `scripts/hooks/`.

## Coding rules

These are the standard every change is held to.

1. **One file per concept.** Don't split a concept across many small files, add barrel or
   index files that only re-export, or create a helper module with a single caller. Merge that
   code into the file of the concept it serves.
2. **Comments only where they're needed.** A comment explains a non-obvious reason. Delete
   comments that restate the code, section banners, stale comments and commented-out code, and
   fix any comment that's wrong.
3. **Strict types and strict linting, with no suppressions.** Use a Pydantic model, TypedDict,
   Literal or Protocol where one fits rather than `Any`. No `cast`, `# type: ignore` or
   `# noqa` in Python. No `eslint-disable`, no `as` casts and no `!` assertions in TypeScript
   where narrowing works. API types in the web app come from the generated schema, not from
   hand-written copies.
4. **Real end-to-end coverage over mocks.** Prefer an integration test or a Playwright spec
   against the real stack to a heavily mocked unit test. Use the existing fakes (`FakeLLM`,
   `FakePeople`, `FakeGmail`) and their modes rather than monkeypatching app internals. A unit
   test that only re-checks what a spec or an API test already covers, or only asserts that a
   mock was called, should go.
5. **Simple and direct.** Delete dead code, unused parameters and exports, and pass-through
   wrappers. Keep one definition of each thing: one `first_name`, one stage tuple, one enum.

## The strict setup

`make check` runs the static checks, and the same target runs in three places:

- **Before each commit.** `make install` points git at `scripts/hooks/` (`git config
  core.hooksPath scripts/hooks`), and the pre-commit hook there runs `make check`. Don't skip it
  with `--no-verify`. If the hook fails, fix what it reports.
- **In CI.** `.github/workflows/ci.yml` runs its parts side by side: the `lint` job runs
  `make lint structure` and the `typecheck` job `make typecheck schema-check`. The `image` job
  builds the web app as Render does.
- **By hand**, with `make check` or one of its parts (`make lint`, `make typecheck`,
  `make schema-check`, `make structure`).

What it runs:

- **Ruff** over `api/`, the root `scripts/` and `web/scripts/ridge.py`, with a broad rule set,
  no ignore lists and `--ignore-noqa`, so a `# noqa` has no effect. Then `ruff format --check`.
- **mypy** in strict mode with `warn_unreachable`, over `app`, `tests`, `migrations` and the
  root scripts. Only `asyncpg`, `boto3` and `botocore` are allowed missing stubs, and their
  use is typed with local Protocols or annotations.
- **Prettier** `--check` over `web/` (`web/.prettierrc.json`: four spaces, double quotes, 100
  columns; generated files are in `web/.prettierignore`). `make format` rewrites the Python and
  the web code in the project's style.
- **ESLint** with typescript-eslint's `strictTypeChecked` and `stylisticTypeChecked` presets on
  the type-aware parser, every rule an error and `--max-warnings 0`, then
  `scripts/check-e2e-mocks.mjs`. **tsc** in strict mode with `noUncheckedIndexedAccess`.
- **shellcheck** on the shell scripts and the hook, and **actionlint** on the workflows. Both
  run from `PATH` when installed, or from their pinned Docker images.
- **The schema check**, which fails when `web/src/lib/api/schema.d.ts` no longer matches the
  API.
- **`scripts/check_structure.py`**, which refuses any loosening of the setup: ruff ignore,
  per-file-ignore or exclude keys, a smaller ruff rule set, mypy strict turned off or a new
  module allowed missing stubs, pytest without `--strict-markers`, `xfail_strict` or warnings as
  errors, ESLint rules set to `off` or `warn` or a missing strict preset, a missing
  `--ignore-noqa` or `--max-warnings 0`, lowered coverage floors, and any `noqa`,
  `type: ignore`, `eslint-disable`, `@ts-ignore`, `@ts-expect-error` or `pragma: no cover` in
  the source.

Raising a floor or adding a rule means changing both the config and `check_structure.py`.
Lowering one is a decision for review, never a way to get a change through.

## Changing code without changing behaviour

A cleanup, refactor or tidy-up keeps the product doing exactly what it did:

- The same routes and response shapes, the same database schema (no new migration), and the
  same prompts and user-facing text.
- The same Temporal workflow and activity names and signatures, so the recorded histories
  still replay. A change that alters the commands a workflow issues needs `workflow.patched`
  first (`.docs/testing.md`, Workflows).
- A bug fix that needs a new API shape (a cursor, an error mapped to 409 or 422 rather than
  500) is fine, followed by `make gen-api` so the web app's types match.
- Leave changes you didn't make alone, and run formatters and `--fix` only on the paths you
  changed.

## Running checks and tests

```sh
make check            # static: lint, types, the API schema and the structure check
make test             # pytest against Postgres (needs make up), then Vitest, with coverage
make test-api         # pytest only; make test-web runs Vitest only
make test-workflows   # the workflow tests and the history replay on their own
make test-migrations  # alembic check, the round trip and upgrades over seeded data
```

`make up` starts Postgres and the Temporal dev server, and `make down` stops them.

Ask the user before running `make e2e`, `make confirm` (which ends with e2e) or
`make image-check`: they start the whole stack and take minutes. Never run the live or paid
targets without the user's go-ahead: `make e2e-live`, `make eval`, `make smoke-llm`,
`make neon-check`, `make hosted-check` and `make record-histories`. The first five reach real
models, People Data Labs or Neon and can cost tokens and credits. `record-histories` rewrites
the histories the replay test checks.

## The agent loop: engine and driver

Every agent run (a chat turn, a sourcing round, a draft, the morning summary) goes through one
loop, split in two:

- **`api/app/agents/engine.py`** is a pure state machine with no I/O. `step(state, input,
  limits)` takes what just happened (`Start`, `ModelReplied`, `ToolRan`, `StepEnded`,
  `TimedOut`, `Failed`) and returns the next state and one command: `CallModel`, `RunTool`,
  `EndStep` or `Finish`. It owns the rules of the loop: the step limit, the token budget, a
  refusal, a text-only answer, and a reply cut off at `max_tokens`. It also holds the neutral
  conversation types every model adapter speaks. `api/tests/agents/test_engine.py` tests it
  directly, with no model, tools or database.
- **`run_agent` in `api/app/agents/runtime.py`** is the driver. It carries out each command:
  it streams the model call (retrying one that fails before it streams anything), runs the tool
  with its scope, ownership and credit checks, logs each step, commits it with the run's ledger
  row when the run commits its steps, and keeps the wall-clock deadline. Then it feeds the
  outcome back to `step`.

A change to when a run stops belongs in the engine. A change to how a model or a tool is
called belongs in the driver.
