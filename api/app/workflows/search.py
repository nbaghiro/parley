"""`SearchWorkflow` (`search:{id}`): keeps a running search's pipeline at its target, from Start
to Close (`.docs/agent-runtime.md` section 2.1).

Each turn of the loop reads the search (`search.look`):

- closed: every running candidate workflow is told to stop, people mid-conversation get a
  closing-note proposal, and the workflow finishes;
- paused (the search, or everything): it waits for `resume`;
- after `rubric_changed`, or on Autopilot when the pipeline has room for people it kept back:
  every fit is recomputed, and people who reach the line are proposed (approved on Autopilot,
  up to the target);
- when fewer than `target` people are in outreach or awaiting approval and the next round is
  due, or after `find_more` (the signal, or a Find more `search.look` finds still unanswered,
  which reconcile wakes the workflow for when the signal was lost): one sourcing round (the
  Sourcer proposes each new person above the line, or approves them on Autopilot, which starts
  their candidate workflow);
- otherwise it waits for the next round, `pipeline_changed`, `rules_changed`, `find_more`,
  `pause` or `close`.

The `rubric_changed` and `find_more` flags live in the input, so a signal that arrives in the
iteration that continues as new is still acted on.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.exceptions import ActivityError

from app.workflows.base import AFTER_FAILURE, AGENT, AGENT_RETRY, QUICK, QUICK_RETRY, Woken

with workflow.unsafe.imports_passed_through():
    from app.activities import search as acts
    from app.workflows.shared import (
        MAX_ITERATIONS,
        SearchInput,
        SearchView,
        SourceIn,
        until,
    )

# A sourcing round can take several minutes: provider searches, email finding and scoring.
ROUND = timedelta(minutes=15)
# Runs recorded before a gave-up rescore or find_more was asked again don't put it back.
PUT_BACK = "search-put-back-gave-up-request"
# How many times in a row a gave-up request is asked again before it's dropped, so a rescore
# that keeps failing can't hold sourcing back for good.
PUT_BACKS = 3
# Runs recorded before a rescore for people kept back stopped being tried once it kept failing.
HOLD_BACK = "search-hold-back-failing-rescore"
# Runs recorded before a Find more stored with the search ran a round without its signal.
STORED_MORE = "search-find-more-stored-with-the-search"


@workflow.defn(name="SearchWorkflow")
class SearchWorkflow(Woken):
    def __init__(self) -> None:
        super().__init__()
        self._input = SearchInput(search_id="")
        self._put_backs = 0
        self._failed_rescores = 0

    @workflow.signal(name="find_more")
    def find_more(self, args: object = None) -> None:
        self._input.find_more = True
        self._signal()

    @workflow.signal(name="rubric_changed")
    def rubric_changed(self, args: object = None) -> None:
        self._input.rescore = True
        self._signal()

    @workflow.signal(name="rules_changed")
    def rules_changed(self, args: object = None) -> None:
        self._signal()

    @workflow.signal(name="pipeline_changed")
    def pipeline_changed(self, args: object = None) -> None:
        self._signal()

    @workflow.signal(name="decided")
    def decided(self, args: object = None) -> None:
        self._signal()

    @workflow.signal(name="pause")
    def pause(self, args: object = None) -> None:
        self._signal()

    @workflow.signal(name="resume")
    def resume(self, args: object = None) -> None:
        self._signal()

    @workflow.signal(name="close")
    def close(self, args: object = None) -> None:
        self._signal()

    @workflow.run
    async def run(self, inp: SearchInput) -> None:
        # A signal that started the workflow arrives before this runs.
        inp.find_more = inp.find_more or self._input.find_more
        inp.rescore = inp.rescore or self._input.rescore
        self._input = inp
        for _ in range(MAX_ITERATIONS):
            try:
                if await self._turn():
                    return
            except ActivityError as e:
                workflow.logger.error("search %s: %s", inp.search_id, e.cause or e)
                await self._wait(inp.timing.of(AFTER_FAILURE))
            if workflow.info().is_continue_as_new_suggested():
                break
        workflow.continue_as_new(self._input)

    async def _turn(self) -> bool:
        sid = self._input.search_id
        timing = self._input.timing
        v: SearchView = await workflow.execute_activity(
            acts.look, sid, start_to_close_timeout=QUICK, retry_policy=QUICK_RETRY
        )
        if not v.exists:
            return True
        if v.status == "closed":
            await workflow.execute_activity(
                acts.close, sid, start_to_close_timeout=QUICK, retry_policy=QUICK_RETRY
            )
            return True
        if v.status != "running" or v.paused:
            await self._wait(timing.recheck)
            return False
        if (
            v.more_asked is not None
            and v.more_asked != self._input.more_seen
            and workflow.patched(STORED_MORE)
        ):
            # Acted on once, whether or not its signal also arrived.
            self._input.more_seen = v.more_asked
            self._input.find_more = True
        if self._input.rescore or (v.waiting and v.active < v.target and not self._held_back()):
            # Cleared first so a signal during the activity asks again.
            asked, self._input.rescore = self._input.rescore, False
            try:
                await workflow.execute_activity(
                    acts.rescore, sid, start_to_close_timeout=AGENT, retry_policy=AGENT_RETRY
                )
            except ActivityError:
                self._failed_rescores += 1
                self._input.rescore = self._input.rescore or self._put_back(asked=asked)
                raise
            self._put_backs = 0
            self._failed_rescores = 0
            return False
        now = workflow.now()
        due = self._input.next_round_at is None or now >= self._input.next_round_at
        if self._input.find_more or (due and v.active < v.target):
            asked, self._input.find_more = self._input.find_more, False
            try:
                await workflow.execute_activity(
                    acts.source_round,
                    SourceIn(search_id=sid, round=self._input.round),
                    start_to_close_timeout=ROUND,
                    retry_policy=AGENT_RETRY,
                )
            except ActivityError:
                self._input.find_more = self._input.find_more or self._put_back(asked=asked)
                raise
            self._put_backs = 0
            self._failed_rescores = 0
            self._input.round += 1
            self._input.next_round_at = workflow.now() + timing.source_every
            return False
        wait = until(now, self._input.next_round_at) if not due else timing.recheck
        await self._wait(wait)
        return False

    def _held_back(self) -> bool:
        """Whether the rescore for people kept back has failed too many times in a row to try
        again before the next sourcing round."""
        return self._failed_rescores > PUT_BACKS and workflow.patched(HOLD_BACK)

    def _put_back(self, *, asked: bool) -> bool:
        """Whether a request whose activity gave up is asked again after the wait: up to
        `PUT_BACKS` times in a row, then it's dropped."""
        if not asked or not workflow.patched(PUT_BACK):
            return False
        if self._put_backs >= PUT_BACKS:
            self._put_backs = 0
            return False
        self._put_backs += 1
        return True
