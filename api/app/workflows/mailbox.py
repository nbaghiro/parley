"""`MailboxWorkflow` (`mailbox:{connection_id}`): watches one Gmail account while the
connection is healthy (`.docs/agent-runtime.md` section 2.3).

Every poll interval it reads Gmail's history since the last history id (`mailbox.sync`), which
records replies and bounces and signals the candidates' workflows. When the token fails, the
connection is marked `failed` (it shows in Needs you) and the workflow waits for `reconnected`.
`stop`, or the connection being removed, ends it. The history id, and the address it belongs to,
are the workflow's own state, carried across continue-as-new: after a reconnect as another
address, the next sync catches up on the new mailbox.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.exceptions import ActivityError

from app.workflows.base import AFTER_FAILURE, AGENT, AGENT_RETRY, Woken

with workflow.unsafe.imports_passed_through():
    from app.activities import mailbox as acts
    from app.workflows.shared import MAX_ITERATIONS, MailboxInput, SyncIn, SyncOut

# Messages that couldn't be read are skipped from then on; only the latest are kept.
SET_ASIDE_MAX = 500
# The shortest poll, for TIME_SCALE runs: a mailbox per test account read every second adds up.
MIN_POLL = timedelta(seconds=3)


@workflow.defn(name="MailboxWorkflow")
class MailboxWorkflow(Woken):
    def __init__(self) -> None:
        super().__init__()
        self._stopped = False

    @workflow.signal(name="reconnected")
    def reconnected(self, args: object = None) -> None:
        self._signal()

    @workflow.signal(name="stop")
    def stop(self, args: object = None) -> None:
        self._stopped = True
        self._signal()

    @workflow.run
    async def run(self, inp: MailboxInput) -> None:
        poll = max(inp.timing.mail_poll, MIN_POLL)
        for _ in range(MAX_ITERATIONS):
            if self._stopped:
                return
            try:
                out: SyncOut = await workflow.execute_activity(
                    acts.sync,
                    SyncIn(
                        connection_id=inp.connection_id,
                        since=inp.history_id,
                        mailbox=inp.mailbox,
                        skip=inp.set_aside,
                    ),
                    start_to_close_timeout=AGENT,
                    retry_policy=AGENT_RETRY,
                )
            except ActivityError as e:
                workflow.logger.error("mailbox %s: %s", inp.connection_id, e.cause or e)
                await self._wait(inp.timing.of(AFTER_FAILURE))
                continue
            if out.state == "gone":
                return
            inp.history_id = out.history_id
            inp.mailbox = out.mailbox
            inp.set_aside = [*inp.set_aside, *out.set_aside][-SET_ASIDE_MAX:]
            if out.state == "failed":
                await self._wait(inp.timing.recheck)
                continue
            await self._wait(poll)
            if workflow.info().is_continue_as_new_suggested():
                break
        if not self._stopped:
            workflow.continue_as_new(inp)
