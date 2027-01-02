"""The JSON shapes from `.docs/data-model.md` section 3, validated on write.

Each `jsonb` column has a model here, and `app.tables.Shaped` validates it on write and reads
it back as the model. Every field of a stored shape has a default, so a column still holding its
`'{}'` default reads as a complete object. Unknown keys are refused, and shapes are frozen: change
one with `model_copy(update=...)` and assign it back, so the change is saved. `dump(...)` is the
JSON form, for prompts and tool results.

`effective_rules(user.rules, search.rules)` is the one place a search's rules are worked out:
the recruiter's defaults with the search's overrides on top.
"""

import re
from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Literal, get_args, overload
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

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
By = Literal["you", "parley"]
Channel = Literal["email", "linkedin"]
Autonomy = Literal["everything", "intros", "autopilot"]
Intent = Literal["interested", "question", "not_now", "decline", "opt_out"]
# The intents Parley may answer alone. Interest always becomes a hand-off.
AnswerIntent = Literal["question", "not_now", "opt_out"]
Trigger = Annotated[str, Field(min_length=1, max_length=200)]


class Shape(BaseModel):
    """Unknown keys are refused, so a typo can't be stored and silently ignored.

    Every field is present in what the API returns, so the output schema marks them all
    required, and the web app's generated types don't have to treat defaults as missing.
    """

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        populate_by_name=True,
        json_schema_serialization_defaults_required=True,
    )


@overload
def dump(shape: BaseModel) -> dict[str, JsonValue]: ...
@overload
def dump(shape: Sequence[BaseModel]) -> list[JsonValue]: ...
def dump(shape: BaseModel | Sequence[BaseModel]) -> dict[str, JsonValue] | list[JsonValue]:
    """The JSON form of a shape (or a list of shapes), for prompts and tool results."""
    if isinstance(shape, BaseModel):
        out: dict[str, JsonValue] = shape.model_dump(mode="json", by_alias=True)
        return out
    return [item.model_dump(mode="json", by_alias=True) for item in shape]


class Step(Shape):
    day: int = Field(ge=0, le=60)
    channel: Channel
    label: str = Field("", max_length=60)
    inmail: bool = Field(
        False,
        description="A LinkedIn step only: true for an InMail (a subject and a longer message), "
        "false for a connection note",
    )

    @model_validator(mode="after")
    def _inmail_on_linkedin(self) -> "Step":
        if self.inmail and self.channel != "linkedin":
            raise ValueError("Only a LinkedIn step can be an InMail")
        return self


def default_sequence() -> list[Step]:
    return [
        Step(day=0, channel="email", label="Intro"),
        Step(day=3, channel="email", label="Follow-up"),
        Step(day=7, channel="linkedin", label="Note"),
    ]


def default_answers() -> list[AnswerIntent]:
    return ["not_now", "question", "opt_out"]


def default_handoff() -> list[str]:
    return ["asks about pay", "asks about visas or terms", "asks to speak to a person"]


Steps = Annotated[list[Step], Field(min_length=1, max_length=10)]
Answers = Annotated[list[AnswerIntent], Field(max_length=3)]
Handoff = Annotated[list[Trigger], Field(max_length=30)]


class QuietHours(Shape):
    from_: Clock = Field("19:00", alias="from")
    to: Clock = "08:00"
    tz: TimeZone = "America/Toronto"


class Exclude(Shape):
    """Companies and email domains Parley never contacts, across every search."""

    companies: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(
        default_factory=list, max_length=500
    )
    domains: list[Annotated[str, Field(min_length=1, max_length=253)]] = Field(
        default_factory=list, max_length=500
    )


class Footer(Shape):
    """Printed under every outbound email. The postal address is required by CAN-SPAM."""

    name: str = Field("", max_length=200)
    address: str = Field("", max_length=300)


class Rules(Shape):
    """`user.rules`: the recruiter's defaults for every search, and the settings that only
    exist for the whole account (`daily_limit`, `quiet_hours`, `exclude`, `footer`,
    `brief_at`)."""

    autonomy: Autonomy = "intros"
    # How many people Parley keeps in outreach for a search.
    target: int = Field(20, ge=1, le=200)
    sequence: Steps = Field(default_factory=default_sequence)
    answers: Answers = Field(default_factory=default_answers)
    handoff: Handoff = Field(default_factory=default_handoff)
    # The same ceiling the Settings form enforces.
    daily_limit: int = Field(40, ge=1, le=200)
    quiet_hours: QuietHours = Field(default_factory=QuietHours)
    exclude: Exclude = Field(default_factory=Exclude)
    footer: Footer = Field(default_factory=Footer)
    brief_at: Clock = "07:00"
    # Provider credits a search may spend (people searched, enriched, emails found and
    # verified). A round that reaches it stops and proposes raising it.
    credits: int = Field(500, ge=0, le=100_000)


class RulesChange(Shape):
    """`PUT /api/settings`: the fields of `user.rules` to replace. An absent key keeps what's
    stored, so a screen (or an older tab) that sends only its own fields can't undo another's."""

    autonomy: Autonomy | None = None
    target: int | None = Field(None, ge=1, le=200)
    sequence: Steps | None = None
    answers: Answers | None = None
    handoff: Handoff | None = None
    daily_limit: int | None = Field(None, ge=1, le=200)
    quiet_hours: QuietHours | None = None
    exclude: Exclude | None = None
    footer: Footer | None = None
    brief_at: Clock | None = None
    credits: int | None = Field(None, ge=0, le=100_000)

    def applied_to(self, rules: Rules) -> Rules:
        changes = {
            k: getattr(self, k) for k in type(self).model_fields if getattr(self, k) is not None
        }
        return rules.model_copy(update=changes)


class SearchRules(Shape):
    """`search.rules`: overrides of the recruiter's defaults. An absent key uses the default;
    the mailbox settings (daily limit, quiet hours) can't be raised per search."""

    autonomy: Autonomy | None = None
    target: int | None = Field(None, ge=1, le=200)
    sequence: Steps | None = None
    answers: Answers | None = None
    handoff: Handoff | None = None
    credits: int | None = Field(None, ge=0, le=100_000)


SEARCH_RULE_KEYS = tuple(SearchRules.model_fields)


def search_rules_dump(rules: SearchRules) -> dict[str, JsonValue]:
    """The JSON form of only the keys the search overrides, as `search.rules` stores them."""
    out: dict[str, JsonValue] = rules.model_dump(mode="json", by_alias=True, exclude_none=True)
    return out


def effective_rules(user_rules: Rules, search_rules: SearchRules | None = None) -> Rules:
    """`user.rules` merged with `search.rules` (`.docs/data-model.md` section 3.2)."""
    if search_rules is None:
        return user_rules
    changes = {
        k: getattr(search_rules, k)
        for k in SEARCH_RULE_KEYS
        if getattr(search_rules, k) is not None
    }
    return user_rules.model_copy(update=changes)


class Section[T](Shape):
    """One brief section, with who last set it and when (`by` and `at` are unset until then)."""

    value: T
    by: By | None = None
    at: datetime | None = None


# The brief goes into every model call for its search, so each part has a size limit.
Short = Annotated[str, Field(max_length=200)]
Items = Annotated[list[Short], Field(max_length=50)]


class Role(Shape):
    title: Short = ""
    company: Short = ""
    location: Short = ""
    level: Short = ""
    salary: Short = ""


class Criteria(Shape):
    must: Items = Field(default_factory=list)
    nice: Items = Field(default_factory=list)
    titles: Items = Field(default_factory=list)
    companies: Items = Field(default_factory=list)
    locations: Items = Field(default_factory=list)
    exclude: Items = Field(default_factory=list)


class RubricLine(Shape):
    line: str = Field(min_length=1, max_length=200)
    detail: str = Field("", max_length=1000)
    weight: int = Field(ge=0, le=100)


class FileRef(Shape):
    """An object in file storage (`app.providers.storage`): its key and the name it had."""

    key: str = Field(min_length=1, max_length=600)
    name: str = Field(min_length=1, max_length=200)


class Source(Shape):
    kind: Literal["paste", "file"] = "paste"
    text: str = ""
    file: FileRef | None = None


Guidance = Annotated[str, Field(min_length=1, max_length=500)]
OBJECTIVE_MAX = 4000
RUBRIC_MAX = 20


class Brief(Shape):
    """`search.brief`: what the role is. The sequence and hand-off triggers are in
    `search.rules`."""

    role: Section[Role] = Field(default_factory=lambda: Section[Role](value=Role()))
    objective: Section[str] = Field(default_factory=lambda: Section[str](value=""))
    criteria: Section[Criteria] = Field(default_factory=lambda: Section[Criteria](value=Criteria()))
    rubric: Section[list[RubricLine]] = Field(
        default_factory=lambda: Section[list[RubricLine]](value=[])
    )
    line: Section[int] = Field(default_factory=lambda: Section[int](value=80))
    # Standing instructions the Writer follows ("never mention the salary range").
    guidance: Section[list[Guidance]] = Field(
        default_factory=lambda: Section[list[Guidance]](value=[])
    )
    source: Section[Source] = Field(default_factory=lambda: Section[Source](value=Source()))

    @field_validator("objective")
    @classmethod
    def _objective_fits(cls, objective: Section[str]) -> Section[str]:
        if len(objective.value) > OBJECTIVE_MAX:
            raise PydanticCustomError(
                "too_long", f"Keep it to {OBJECTIVE_MAX:,} characters or fewer."
            )
        return objective

    @field_validator("rubric")
    @classmethod
    def _rubric_fits(cls, rubric: Section[list[RubricLine]]) -> Section[list[RubricLine]]:
        if len(rubric.value) > RUBRIC_MAX:
            raise PydanticCustomError("too_long", f"Keep it to {RUBRIC_MAX} lines or fewer.")
        return rubric


def brief_view(brief: Brief) -> dict[str, JsonValue]:
    """The brief as the model reads it: its source by kind only, without the text."""
    view = dump(brief)
    view["source"] = {"kind": brief.source.value.kind}
    return view


# Sections the recruiter and the Planner can edit. `source` is the description itself.
Editable = Literal["role", "objective", "criteria", "rubric", "line", "guidance"]
EDITABLE: tuple[Editable, ...] = get_args(Editable)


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


OriginKind = Literal["paste", "pdf", "export", "pdl"]


class Origin(Shape):
    """Where a person first came from. Required on every person (provenance)."""

    kind: OriginKind
    fetched_at: datetime
    provider_id: str | None = None
    # Whose provider key found them: the recruiter's own, or Parley's.
    key_owner: Literal["recruiter", "parley"] | None = None
    # The uploaded file, for `pdf` and `export`.
    file: FileRef | None = None
    basis: Literal["legitimate_interest"] = "legitimate_interest"


VerdictResult = Literal["met", "partial", "missed"]


class Verdict(Shape):
    line: str
    result: VerdictResult
    evidence: str = ""


NextStepKind = Literal["send", "wait_reply", "wait_you", "check_in", "none"]


class NextStep(Shape):
    """`candidate.next_step`: a display copy of what the candidate workflow is waiting for."""

    kind: NextStepKind
    label: str = ""
    at: datetime | None = None
    message_id: str | None = None
    decision_id: str | None = None
    # A send a reply stops (a step in the sequence), as against an answer or a closing note.
    # True by default so a step stored before this field reads as it did.
    until_reply: bool = True


class PersonPayload(Shape):
    pass


class MessagePayload(Shape):
    # Set when the Guard stopped a message that would have sent without approval: its reason.
    guard: str | None = None


class ReplyPayload(Shape):
    reply_id: str
    intent: Intent | None = None
    summary: str = ""


class HandoffPayload(Shape):
    why: str = ""
    # The hand-off rule the reply matched ("asks about pay"); empty when it was interest.
    rule: str = ""


class ProposalPayload(Shape):
    # The change, keyed like `search.brief` sections or `search.rules` keys.
    change: dict[str, JsonValue] = Field(default_factory=dict)
    why: str = ""


class ResumePayload(Shape):
    # The candidates a lifted exclusion had stopped, in the order they were found.
    candidate_ids: list[str] = Field(default_factory=list)


class PersonAnswer(Shape):
    approve: bool


class MessageAnswer(Shape):
    approve: bool


class ReplyAnswer(Shape):
    send: bool = False
    take_over: bool = False


class HandoffAnswer(Shape):
    handled: bool = False
    reply_myself: bool = False


class ProposalAnswer(Shape):
    accept: bool


class ResumeAnswer(Shape):
    resume: bool


DecisionKind = Literal["person", "message", "reply", "handoff", "proposal", "resume"]

PAYLOADS: dict[DecisionKind, type[Shape]] = {
    "person": PersonPayload,
    "message": MessagePayload,
    "reply": ReplyPayload,
    "handoff": HandoffPayload,
    "proposal": ProposalPayload,
    "resume": ResumePayload,
}
ANSWERS: dict[DecisionKind, type[Shape]] = {
    "person": PersonAnswer,
    "message": MessageAnswer,
    "reply": ReplyAnswer,
    "handoff": HandoffAnswer,
    "proposal": ProposalAnswer,
    "resume": ResumeAnswer,
}


CardType = Literal[
    "plan",
    "people",
    "person",
    "draft",
    "reply",
    "needs",
    "stats",
    "file",
    "proposal",
    "connection",
    "resume",
]


class CardRef(Shape):
    type: CardType
    ref: str = Field(min_length=1)


class Attachment(Shape):
    """A file attached to a turn, in file storage."""

    key: str = Field(min_length=1, max_length=600)
    name: str = Field(min_length=1, max_length=200)
    type: str = Field("application/octet-stream", max_length=120)
    pages: int | None = None
