"""`DayWorkflow` (`user:{id}:day`): one run per recruiter per day, started by a Temporal schedule
at their `brief_at` in their time zone (`.docs/agent-runtime.md` section 2.4, and
`app.temporal.day_schedule`).

It writes the morning brief, sends the daily digest, proposes changes to searches that have
gone quiet or whose proposals keep being skipped, and runs the retention sweep. Each job is its
own activity, so one failing doesn't stop the rest.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

from app.workflows.base import AGENT, AGENT_RETRY, QUICK, QUICK_RETRY

# The digest's retries outlast `sending.LOOK_AGAIN` (the last attempt starts about 6.5
# minutes in, against 3), so a note Gmail took without answering is looked for in Sent until
# it's found or given up, never sent twice.
DIGEST_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=5), maximum_interval=timedelta(minutes=2), maximum_attempts=8
)

with workflow.unsafe.imports_passed_through():
    from app.activities import day as acts
    from app.workflows.shared import DayIn, DayInput


@workflow.defn(name="DayWorkflow")
class DayWorkflow:
    @workflow.run
    async def run(self, inp: DayInput) -> list[str]:
        at = workflow.now()
        day = DayIn(user_id=inp.user_id, at=at)
        failed: list[str] = []
        jobs = [
            (acts.brief, AGENT, AGENT_RETRY),
            (acts.digest, AGENT, DIGEST_RETRY),
            (acts.quiet_searches, QUICK, QUICK_RETRY),
            (acts.skip_patterns, QUICK, QUICK_RETRY),
            (acts.sweep, QUICK, QUICK_RETRY),
        ]
        for job, timeout, retry in jobs:
            try:
                await workflow.execute_activity(
                    job, day, start_to_close_timeout=timeout, retry_policy=retry
                )
            except ActivityError as e:
                workflow.logger.error(
                    "day %s: %s failed: %s", inp.user_id, job.__name__, e.cause or e
                )
                failed.append(job.__name__)
        return failed
