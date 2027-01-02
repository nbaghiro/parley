"""The worker can load what it registers.

This builds the worker the way `python -m app.worker` does (`app.temporal.build_worker`, with
`app.temporal.workflows()` and `app.activities.ACTIVITIES`) against the time-skipping test
server, without starting it. Temporal's `Worker` validates each workflow as it's built by
importing its module inside the workflow sandbox, so a workflow module that reaches the
database code outside `workflow.unsafe.imports_passed_through()` fails here, by name, rather
than leaving a deployed worker unable to start.
"""

import uuid

from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment

from app.activities import ACTIVITIES
from app.temporal import build_worker, workflows


async def test_the_worker_builds_with_every_workflow_and_activity() -> None:
    async with await WorkflowEnvironment.start_time_skipping(
        data_converter=pydantic_data_converter
    ) as env:
        worker = build_worker(env.client, f"test-{uuid.uuid4()}")
        registered = worker.config()
        assert list(registered.get("workflows", [])) == workflows()
        assert list(registered.get("activities", [])) == list(ACTIVITIES)
