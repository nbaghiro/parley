"""The JSON shapes from plan section 4.2, validated on write.

Each `jsonb` column has a model here. Write through `dump(...)` so what lands in the database
has passed validation, and read through `Model.model_validate(row.column)`. Every field has a
default, so a column still holding its `'{}'` default reads as a complete object.
"""

import re
from datetime import datetime
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

# --- shared pieces ---------------------------------------------------------------------------

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _clock(value: str) -> str:
    if not _HHMM.match(value):
        raise ValueError("Use a 24-hour time such as 08:00")
    return value


def _zone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise ValueError("Use a time zone name such as America/Toronto") from e
    return value


Clock = Annotated[str, AfterValidator(_clock)]
TimeZone = Annotated[str, AfterValidator(_zone)]
Author = Literal["user", "planner"]


class Shape(BaseModel):
    """Unknown keys are refused, so a typo can't be stored and silently ignored.

    Every field is present in what the API returns, so the output schema marks them all
    required, and the web app's generated types don't have to treat defaults as missing.
    """

    model_config = ConfigDict(
        extra="forbid", populate_by_name=True, json_schema_serialization_defaults_required=True
    )


def dump(shape: BaseModel | list[Any]) -> Any:
    """The JSON-ready form of a shape (or a list of shapes), for writing to a `jsonb` column."""
    if isinstance(shape, list):
        return [item.model_dump(mode="json", by_alias=True) for item in shape]
    return shape.model_dump(mode="json", by_alias=True)


# --- user.rules ------------------------------------------------------------------------------


class QuietHours(Shape):
    from_: Clock = Field("19:00", alias="from")
    to: Clock = "08:00"
    tz: TimeZone = "America/Toronto"


class Footer(Shape):
    """Printed under every outbound email. The postal address is required by CAN-SPAM."""

    name: str = Field("", max_length=200)
    address: str = Field("", max_length=300)


class Rules(Shape):
    approval: Literal["every_message", "intro_only"] = "every_message"
    # The same ceiling the Settings form enforces (DAILY_LIMIT_MAX in web/src/lib/rules.ts).
    daily_limit: int = Field(40, ge=1, le=200)
    quiet_hours: QuietHours = Field(default_factory=QuietHours)
    handoff: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(
        default_factory=lambda: [
            "asks about pay",
            "asks to speak to a person",
            "wants to reschedule",
        ],
        max_length=30,
    )
    footer: Footer = Field(default_factory=Footer)
    brief_at: Clock = "07:00"


# --- search.brief ----------------------------------------------------------------------------


class Section[T](Shape):
    """One brief section, with who last set it and when (`by` and `at` are unset until then)."""

    value: T
    by: Author | None = None
    at: datetime | None = None


class Role(Shape):
    title: str = ""
    company: str = ""
    location: str = ""
    level: str = ""
    salary: str = ""


class Criteria(Shape):
    must: list[str] = Field(default_factory=list)
    nice: list[str] = Field(default_factory=list)
    titles: list[str] = Field(default_factory=list)
    companies: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)


class RubricLine(Shape):
    line: str = Field(min_length=1)
    detail: str = ""
    weight: int = Field(ge=0, le=100)


class Step(Shape):
    day: int = Field(ge=0, le=60)
    channel: Literal["email", "linkedin"]
    label: str = ""


class Source(Shape):
    kind: Literal["paste", "file"] = "paste"
    text: str = ""
    file: str | None = None


class Brief(Shape):
    role: Section[Role] = Field(default_factory=lambda: Section[Role](value=Role()))
    objective: Section[str] = Field(default_factory=lambda: Section[str](value=""))
    criteria: Section[Criteria] = Field(default_factory=lambda: Section[Criteria](value=Criteria()))
    rubric: Section[list[RubricLine]] = Field(
        default_factory=lambda: Section[list[RubricLine]](value=[])
    )
    line: Section[int] = Field(default_factory=lambda: Section[int](value=80))
    sequence: Section[list[Step]] = Field(
        default_factory=lambda: Section[list[Step]](
            value=[
                Step(day=0, channel="email", label="Intro"),
                Step(day=3, channel="linkedin", label="Note"),
            ]
        )
    )
    handoff: Section[list[str]] = Field(default_factory=lambda: Section[list[str]](value=[]))
    source: Section[Source] = Field(default_factory=lambda: Section[Source](value=Source()))


BRIEF_SECTIONS = tuple(Brief.model_fields)


# --- candidate -------------------------------------------------------------------------------


class CareerItem(Shape):
    from_: str | None = Field(None, alias="from")
    to: str | None = None
    title: str = ""
    company: str = ""
    detail: str = ""


class Profile(Shape):
    title: str = ""
    company: str = ""
    location: str = ""
    years: float | None = None
    summary: str = ""
    skills: list[str] = Field(default_factory=list)
    career: list[CareerItem] = Field(default_factory=list)


class Origin(Shape):
    """Where a candidate came from. Required on every candidate (provenance, section 10)."""

    kind: Literal["paste", "pdf", "export", "pdl", "apollo"]
    fetched_at: datetime
    provider_id: str | None = None
    basis: Literal["legitimate_interest"] = "legitimate_interest"


class Verdict(Shape):
    line: str
    result: Literal["met", "partial", "missed"]
    evidence: str = ""


# --- message.cards ---------------------------------------------------------------------------

CardType = Literal["plan", "people", "person", "draft", "reply", "needs", "stats", "notice", "file"]


class CardRef(Shape):
    type: CardType
    ref: str = Field(min_length=1)
