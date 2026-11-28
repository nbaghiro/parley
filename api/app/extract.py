"""Text from an uploaded file: PDFs (with pypdf) and plain text or Markdown.

Used for job descriptions attached in the composer (M2), and for LinkedIn profile PDFs and
Recruiter or Sales Navigator CSV exports (M3). The result is the text Parley reads plus the
page count, or an `Unreadable` error whose message can be shown to the recruiter as it is.

Extraction is synchronous and can take seconds on a long PDF, so async callers run it in a
worker thread (`starlette.concurrency.run_in_threadpool`), never on the event loop.
"""

import io
from dataclasses import dataclass
from pathlib import PurePath

from pypdf import PdfReader
from pypdf.errors import PyPdfError

MAX_BYTES = 10 * 1024 * 1024
MAX_CHARS = 200_000
# A job description or a LinkedIn profile is a few pages. The cap keeps one upload from tying
# up a worker thread on a book-length PDF.
MAX_PAGES = 100
TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".text"}
# A Recruiter or Sales Navigator export of a few thousand people.
MAX_CSV_CHARS = 3_000_000


@dataclass(frozen=True)
class Extracted:
    content_type: str
    pages: int | None
    text: str


class Unreadable(ValueError):
    """The file can't be read; the message says why, for the recruiter."""


def _clean(text: str) -> str:
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()[:MAX_CHARS]


def _pdf(data: bytes) -> Extracted:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise Unreadable("This PDF is password protected. Remove the password and try again.")
        if len(reader.pages) > MAX_PAGES:
            raise Unreadable(
                f"This PDF has over {MAX_PAGES} pages. Upload the pages that matter "
                "or paste the text."
            )
        pages = [page.extract_text() or "" for page in reader.pages]
    # `PyPdfError` is pypdf's base class: it covers `PdfReadError`, `ParseError` and
    # `LimitReachedError` (its guard against streams that inflate past a limit). Malformed
    # files are also known to raise plain Python errors from inside pypdf, so those are caught
    # too; any of them means the file can't be read, never a server error.
    except (
        PyPdfError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        RecursionError,
    ) as e:
        if isinstance(e, Unreadable):
            raise
        raise Unreadable("This PDF couldn't be read. Try saving it again or paste the text.") from e
    text = _clean("\n\n".join(pages))
    if not text:
        raise Unreadable(
            "This PDF has no text Parley can read. It may be a scan; paste the text instead."
        )
    return Extracted("application/pdf", len(pages), text)


def _text(data: bytes, suffix: str) -> Extracted:
    if b"\x00" in data[:4096]:
        raise Unreadable("This file isn't plain text. Upload a PDF or a text file.")
    text = _clean(data.decode("utf-8", errors="replace").lstrip("﻿"))
    if not text:
        raise Unreadable("This file is empty.")
    return Extracted("text/markdown" if suffix in {".md", ".markdown"} else "text/plain", 1, text)


def _csv(data: bytes) -> Extracted:
    if b"\x00" in data[:4096]:
        raise Unreadable("This file isn't a CSV. Export it from LinkedIn again as CSV.")
    # Kept as it is (no line clean-up): quoted cells can hold blank lines.
    text = data.decode("utf-8-sig", errors="replace").strip()[:MAX_CSV_CHARS]
    if not text:
        raise Unreadable("This file is empty.")
    return Extracted("text/csv", None, text)


def extract(name: str, data: bytes) -> Extracted:
    if not data:
        raise Unreadable("This file is empty.")
    if len(data) > MAX_BYTES:
        raise Unreadable("This file is over 10 MB. Upload a smaller file.")
    suffix = PurePath(name).suffix.lower()
    if data.startswith(b"%PDF") or suffix == ".pdf":
        return _pdf(data)
    if suffix == ".csv":
        return _csv(data)
    if suffix in TEXT_SUFFIXES or not suffix:
        return _text(data, suffix)
    raise Unreadable(
        "Parley can read PDFs, text files and CSV exports. Upload one of those or paste the text."
    )
