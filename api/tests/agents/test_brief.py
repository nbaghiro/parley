"""Brief parsing: the structured answer becomes the brief, and the recruiter's sections stay."""

from datetime import UTC, datetime

from app.agents.brief import BriefDraft, apply_draft, parse_brief
from app.agents.fake import FakeLLM, fake_brief
from app.demo import PAYMENTS_JD
from app.shapes import Brief, Section, Source


def test_the_fake_reads_a_description_by_pattern() -> None:
    draft = BriefDraft.model_validate(
        fake_brief(f"<job_description>\n{PAYMENTS_JD}\n</job_description>")
    )
    assert draft.title == "Senior Backend Engineer, Payments"
    assert draft.role.company == "Northwind"
    assert draft.role.level == "Senior"
    assert draft.role.location == "Toronto or remote in Canada"
    # A role that takes remote people says so in its locations, so the search isn't held to
    # Toronto.
    assert draft.criteria.locations == ["Toronto", "Remote"]
    assert "Go" in draft.criteria.must
    assert "Java" in draft.criteria.must
    assert "6+ years of experience" in draft.criteria.must
    assert sum(r.weight for r in draft.rubric) == 100
    assert draft.line == 80


async def test_parse_brief_asks_for_structured_output_at_high_effort() -> None:
    fake = FakeLLM(structured={"brief": {**fake_brief(PAYMENTS_JD), "line": 140}})
    parsed = await parse_brief(fake, PAYMENTS_JD)
    assert fake.structured_calls == [("brief", "high")]
    assert parsed.draft.line == 100  # clamped to the 0 to 100 scale
    assert parsed.usage.total > 0


def test_apply_draft_keeps_what_the_recruiter_set() -> None:
    current = Brief(line=Section[int](value=70, by="you", at=datetime.now(UTC)))
    draft = BriefDraft.model_validate(fake_brief(PAYMENTS_JD))
    applied = apply_draft(current, draft, Source(kind="paste", text=PAYMENTS_JD))
    assert applied.kept == ["line"]
    assert "role" in applied.written
    assert "line" not in applied.written
    assert applied.brief.line.value == 70
    assert applied.brief.line.by == "you"
    assert applied.brief.role.by == "parley"
    assert applied.brief.role.at is not None
    assert applied.brief.source.value.text == PAYMENTS_JD
