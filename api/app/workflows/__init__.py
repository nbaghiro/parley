"""Temporal workflows (`.docs/agent-runtime.md` section 2). Workflow code is deterministic: it
reads its input, waits, and chooses the next activity. Activities (`app.activities`) do the
I/O.

The package imports nothing itself, so an activity can import `app.workflows.shared` without
pulling in the workflows that import it back. `app.temporal.workflows` lists them for the
worker."""
