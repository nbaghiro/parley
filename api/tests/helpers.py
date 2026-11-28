"""Helpers shared by the tests (fixtures live in conftest.py)."""

import json
import zlib
from dataclasses import dataclass
from typing import Any

from httpx import AsyncClient, Response

from app.auth import mint_dev_token
from app.tables import User


def token_for(user: User) -> str:
    return mint_dev_token(user.email, user.name)


def sign_in(client: AsyncClient, user: User) -> None:
    """Send a development bearer token for `user` on every request `client` makes."""
    client.headers["Authorization"] = f"Bearer {token_for(user)}"


@dataclass(frozen=True)
class Event:
    event: str
    data: dict[str, Any]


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
        events.append(Event(name, json.loads(data) if data else {}))
    return events


async def send(client: AsyncClient, body: str, **extra: Any) -> tuple[Response, list[Event]]:
    """POST /api/messages and read the whole stream."""
    r = await client.post("/api/messages", json={"body": body, **extra})
    return r, parse_sse(r.text) if r.status_code == 200 else []


def text_of(events: list[Event]) -> str:
    return "".join(e.data["delta"] for e in events if e.event == "text")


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
