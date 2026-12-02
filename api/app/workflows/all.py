"""Every workflow the worker runs."""

from typing import Any

from app.workflows.candidate import CandidateWorkflow
from app.workflows.day import DayWorkflow
from app.workflows.mailbox import MailboxWorkflow
from app.workflows.search import SearchWorkflow

WORKFLOWS: list[type[Any]] = [SearchWorkflow, CandidateWorkflow, MailboxWorkflow, DayWorkflow]
