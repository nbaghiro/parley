"""Helpers shared by the tests (fixtures live in conftest.py)."""

import asyncio
import importlib.util
import json
import uuid
import zlib
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from httpx import AsyncClient, Response
from pydantic import JsonValue
from sqlalchemy import Executable, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.engine import ToolResults
from app.agents.fake import FakeLLM, text_turn, tool_turn
from app.agents.roles import Role
from app.agents.runtime import RunContext, RunInputs, run_agent
from app.auth import mint_dev_token
from app.db import get_sessionmaker
from app.settings import Settings
from app.tables import Activity, Candidate, Json, Search, User


def token_for(user: User) -> str:
    return mint_dev_token(user.email, user.name)


def sign_in(client: AsyncClient, user: User) -> None:
    """Send a development bearer token for `user` on every request `client` makes."""
    client.headers["Authorization"] = f"Bearer {token_for(user)}"


@dataclass(frozen=True)
class Event:
    event: str
    data: Json


def parse_sse(text: str) -> list[Event]:
    events: list[Event] = []
    for block in text.strip().split("\n\n"):
        if not block.strip():
            continue
        name, data = "message", ""
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[len("event: ") :]
            elif line.startswith("data: "):
                data += line[len("data: ") :]
        events.append(Event(name, obj(json.loads(data)) if data else {}))
    return events


async def send(client: AsyncClient, body: str, **extra: JsonValue) -> tuple[Response, list[Event]]:
    """POST /api/chat and read the whole stream."""
    r = await client.post("/api/chat", json={"body": body, **extra})
    return r, parse_sse(r.text) if r.status_code == 200 else []


async def resolve(client: AsyncClient, decision_id: uuid.UUID | str, word: str) -> Response:
    """Answer one decision the way Needs you does, through POST /api/decisions/resolve."""
    body = {"decision_ids": [str(decision_id)], "answer": word}
    return await client.post("/api/decisions/resolve", json=body)


async def card(client: AsyncClient, key: str) -> Json:
    """The card with this key, as GET /api/cards answers it."""
    r = await client.get("/api/cards", params={"ref": key})
    assert r.status_code == 200, r.text
    [found] = items(r.json())
    return obj(found)


def text_of(events: list[Event]) -> str:
    return "".join(string(e.data["delta"]) for e in events if e.event == "text")


def pdf_bytes(pages: list[list[str]], *, inflate_to: int | None = None) -> bytes:
    """A small, valid PDF with one text line per entry on each page (Helvetica, no
    compression), for testing extraction without a binary fixture.

    With `inflate_to`, each content stream is padded with spaces to that many bytes and
    FlateDecode-compressed, which makes a small file that inflates to a large one (the shape
    of a decompression bomb)."""
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog = add(b"")  # filled in below
    pages_id = add(b"")
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    kids: list[int] = []
    for lines in pages:
        ops = [b"BT /F1 11 Tf 72 740 Td 14 TL"]
        for line in lines:
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            ops.append(b"(" + escaped.encode("latin-1") + b") Tj T*")
        ops.append(b"ET")
        stream = b"\n".join(ops)
        flate = b""
        if inflate_to is not None:
            stream = zlib.compress(stream.ljust(inflate_to, b" "), 9)
            flate = b" /Filter /FlateDecode"
        content = add(
            b"<< /Length %d%s >>\nstream\n" % (len(stream), flate) + stream + b"\nendstream"
        )
        page = add(
            b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>"
            % (pages_id, font, content)
        )
        kids.append(page)
    objects[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id
    objects[pages_id - 1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
        b" ".join(b"%d 0 R" % k for k in kids),
        len(kids),
    )

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        catalog,
        xref,
    )
    return bytes(out)


async def eventually[T](
    read: Callable[[], Awaitable[T]],
    ok: Callable[[T], bool] = bool,
    *,
    seconds: float = 15.0,
) -> T:
    """Read until `ok` holds, in real time (in a workflow test, workflow time stands still
    meanwhile)."""
    deadline = asyncio.get_running_loop().time() + seconds
    while True:
        value = await read()
        if ok(value):
            return value
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"Still {value!r} after {seconds} seconds")
        await asyncio.sleep(0.05)


async def held_on_lock(count: int = 1, seconds: float = 10.0) -> None:
    """Wait until `count` sessions are queued for an advisory lock (a thread's turn lock), the
    proof that what a test started is held back rather than merely slow."""
    deadline = asyncio.get_running_loop().time() + seconds
    query = text(
        "select count(*) from pg_locks l join pg_database d on d.oid = l.database"
        " where l.locktype = 'advisory' and not l.granted and d.datname = current_database()"
    )
    while True:
        async with get_sessionmaker()() as s:
            waiting = await s.scalar(query)
        if waiting == count:
            return
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"{waiting} sessions waiting for a lock after {seconds} seconds")
        await asyncio.sleep(0.02)


QUEUED = text(
    "select count(*) from pg_stat_activity"
    " where datname = current_database() and wait_event_type = 'Lock'"
)


async def queued_for_rows(count: int, seconds: float = 10.0) -> None:
    """Wait until `count` sessions are queued for a lock, as `held_on_lock` does for advisory
    locks."""
    await eventually(_queued, lambda n: n >= count, seconds=seconds)


async def _queued() -> int:
    async with get_sessionmaker()() as s:
        return await s.scalar(QUEUED) or 0


async def at_once[T](hold: Executable, *calls: Awaitable[T], seconds: float = 10.0) -> list[T]:
    """Run `calls` while another session holds the rows `hold` locks (a `SELECT ... FOR
    UPDATE`): each starts once the one before is queued for a lock (or has finished), so they
    queue in the order given, and all are let go together. Every call has read what it reads
    before its first lock by then, so a race between requests plays out the same way on every
    run instead of now and then."""
    tasks: list[asyncio.Future[T]] = []
    async with get_sessionmaker()() as holder:
        await holder.execute(hold)
        for call in calls:
            tasks.append(asyncio.ensure_future(call))

            def ready(waiting: int) -> bool:
                return waiting + sum(t.done() for t in tasks) >= len(tasks)

            await eventually(_queued, ready, seconds=seconds)
        await holder.commit()
    return list(await asyncio.gather(*tasks))


NEON_MAIN_AUTH_URL = (
    "https://ep-broad-sound-be9vgz2a.neonauth.c-9.us-east-2.aws.neon.tech/neondb/auth"
)


def production(**overrides: str) -> Settings:
    """Settings for production with a real-looking value for everything it requires."""
    values = {
        "environment": "production",
        "database_url": "postgresql+asyncpg://parley:secret@ep-main.us-east-2.aws.neon.tech/neondb",
        "client_ip_header": "CF-Connecting-IP",
        "secret_key": "x" * 48,
        "app_url": "https://parley.example",
        "api_url": "https://api.parley.example",
        "neon_auth_url": NEON_MAIN_AUTH_URL,
        # The test run switches these on through the environment (conftest.py).
        "auth_dev_issuer": "false",
        "auth_stand_in": "false",
        "llm": "anthropic",
        "anthropic_api_key": "anthropic-key",
        "fake_providers": "false",
        "millionverifier_api_key": "mv-key",
        "findymail_api_key": "fm-key",
        "pdl_api_key": "pdl-key",
        "stripe_secret_key": "rk_placeholder",
        "stripe_webhook_secret": "whsec_placeholder",
        "stripe_price_monthly": "price_monthly",
        "stripe_price_annual": "price_annual",
        "google_client_id": "client-id",
        "google_client_secret": "client-secret",
        "temporal_address": "parley.a1b2c.tmprl.cloud:7233",
        "temporal_api_key": "temporal-key",
        "storage_url": "r2://parley-files",
        "r2_endpoint": "https://account.r2.cloudflarestorage.com",
        "r2_access_key_id": "r2-id",
        "r2_secret_access_key": "r2-secret",
    }
    values.update(overrides)
    return Settings.model_validate(values)


def load_script(path: Path) -> ModuleType:
    """A script outside the app (under scripts/), imported from its path."""
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def verbs(session: AsyncSession, candidate_id: uuid.UUID) -> Counter[str]:
    """How many times each Activity verb was recorded for a candidate."""
    rows = await session.scalars(select(Activity.verb).where(Activity.candidate_id == candidate_id))
    return Counter(rows.all())


def obj(value: JsonValue) -> Json:
    """A JSON value checked to be an object."""
    assert isinstance(value, dict)
    return value


def items(value: JsonValue) -> list[JsonValue]:
    """A JSON value checked to be an array."""
    assert isinstance(value, list)
    return value


def string(value: JsonValue) -> str:
    """A JSON value checked to be a string."""
    assert isinstance(value, str)
    return value


def count_of(data: Json, key: str) -> int:
    """A whole number kept in a JSON column (an activity's tokens or steps), checked to be one."""
    value = data[key]
    assert isinstance(value, int)
    return value


async def run_tool(
    session: AsyncSession,
    user: User,
    search: Search | None,
    tool: str,
    args: Mapping[str, JsonValue],
    *,
    role: Role,
    candidate: Candidate | None = None,
    inputs: RunInputs | None = None,
) -> tuple[RunContext, Json, bool]:
    """Run `role` for one tool call, scripted with the FakeLLM. Returns the run's context (its
    `credits` are what the call charged), the result the model got back and whether it failed."""
    llm = FakeLLM([tool_turn(tool, dict(args)), text_turn("Done.")])
    ctx = RunContext(
        session=session,
        user=user,
        search=search,
        run_id=uuid.uuid4(),
        role=role.name,
        llm=llm,
        candidate_id=candidate.id if candidate else None,
        inputs=inputs or RunInputs(),
    )
    async for _ in run_agent(ctx, system=[], history=[], tools=list(role.tools), effort="low"):
        pass
    results = llm.seen_history[1][-1]
    assert isinstance(results, ToolResults)
    return ctx, results.results[0].content, results.results[0].is_error
