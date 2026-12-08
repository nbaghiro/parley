"""Replaying recorded workflow histories against the current workflow code
(`.docs/testing-plan.md` section 3.4).

A running search, sequence or mailbox watch lives for weeks, and every worker that picks one up
replays its history to rebuild its state. If the code now makes different decisions from the
ones in the history (another activity, a timer in a new place, a signal handled differently),
Temporal can't carry on and the run is stuck. These tests replay the histories saved under
`histories/` by `make record-histories`, so that break fails here instead of in production.

When a change is meant to behave differently for runs already in flight, guard it with
`workflow.patched("...")` so old histories take the old path, then re-record. Re-recording
alone would hide the break from these tests without making the running workflows safe.

Nothing here needs Postgres or a Temporal server: the replayer runs the workflow code against
the saved events.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel
from temporalio.client import WorkflowHistory
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.worker import Replayer

from app.workflows.all import WORKFLOWS
from app.workflows.shared import CandidateInput, DayInput, MailboxInput, SearchInput
from tests.workflows.conftest import HISTORIES

# `histories/kept/` holds older histories kept by hand; `make record-histories` leaves it alone.
SAVED = sorted(HISTORIES.glob("**/*.json"))


def load(path: Path) -> WorkflowHistory:
    return WorkflowHistory.from_json(path.stem, path.read_text(encoding="utf-8"))


def started(path: Path) -> Any:
    return load(path).events[0].workflow_execution_started_event_attributes


def test_every_workflow_has_a_recorded_history() -> None:
    # Each workflow class is registered under its own name.
    assert {started(path).workflow_type.name for path in SAVED} >= {w.__name__ for w in WORKFLOWS}


def test_a_continued_run_is_recorded_for_each_looping_workflow() -> None:
    """The input a run continues with carries the loop's state (a held send, the next round,
    the mailbox's history id), so a renamed or dropped field breaks the next run."""
    continued = {
        started(path).workflow_type.name
        for path in SAVED
        if started(path).continued_execution_run_id
    }
    assert continued >= {"CandidateWorkflow", "SearchWorkflow", "MailboxWorkflow"}


INPUTS: dict[str, type[BaseModel]] = {
    "SearchWorkflow": SearchInput,
    "CandidateWorkflow": CandidateInput,
    "MailboxWorkflow": MailboxInput,
    "DayWorkflow": DayInput,
}


def fields_of(model: type[BaseModel], value: Any) -> set[str]:
    """Every field path in `value` that `model` no longer has (nested models included)."""
    missing: set[str] = set()
    for key, inner in value.items():
        field = model.model_fields.get(key)
        if field is None:
            missing.add(key)
        elif (
            isinstance(inner, dict)
            and isinstance(field.annotation, type)
            and issubclass(field.annotation, BaseModel)
        ):
            missing |= {f"{key}.{k}" for k in fields_of(field.annotation, inner)}
    return missing


@pytest.mark.parametrize("path", SAVED, ids=[p.stem for p in SAVED])
def test_the_recorded_input_has_no_field_the_code_dropped(path: Path) -> None:
    """A field renamed or removed from a workflow's input still parses (Pydantic ignores what
    it doesn't know), but the state it carried across continue-as-new is lost. A run in flight
    would carry on with it gone, so it fails here instead."""
    attributes = started(path)
    [payload] = attributes.input.payloads
    value = json.loads(payload.data)
    assert fields_of(INPUTS[attributes.workflow_type.name], value) == set()


@pytest.mark.parametrize("path", SAVED, ids=[p.stem for p in SAVED])
async def test_the_recorded_history_replays(path: Path) -> None:
    replayer = Replayer(workflows=WORKFLOWS, data_converter=pydantic_data_converter)
    result = await replayer.replay_workflow(load(path), raise_on_replay_failure=False)
    assert result.replay_failure is None, f"{path.name}: {result.replay_failure}"
