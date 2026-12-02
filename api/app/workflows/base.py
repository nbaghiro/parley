"""What every workflow shares: signals wake the loop, and waits end on a signal or a timer."""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

# Activities that only read or write Postgres.
QUICK = timedelta(seconds=30)
QUICK_RETRY = RetryPolicy(maximum_interval=timedelta(minutes=1), maximum_attempts=10)
# Activities that run an agent, call a model or a provider.
AGENT = timedelta(minutes=5)
AGENT_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=5), maximum_interval=timedelta(minutes=2), maximum_attempts=5
)
# How long a loop waits after an activity gave up, before it looks again.
AFTER_FAILURE = timedelta(minutes=10)


class Woken:
    """A workflow whose signals set `_wake`, and whose loop waits on it."""

    def __init__(self) -> None:
        self._wake = False

    def _signal(self) -> None:
        self._wake = True

    async def _wait(self, duration: timedelta | None) -> bool:
        """Wait for a signal, or until `duration` has passed. True when a signal woke it."""
        if self._wake:
            self._wake = False
            return True
        if duration is not None and duration <= timedelta(0):
            return False
        try:
            await workflow.wait_condition(lambda: self._wake, timeout=duration)
        except TimeoutError:
            return False
        self._wake = False
        return True
