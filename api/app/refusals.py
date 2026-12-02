"""The errors a recruiter's action can raise, shared by the domain modules and the cards. They
live outside `app.cards` so domain code can raise them without loading every card module."""


class CardNotFound(Exception):
    """The row doesn't exist or belongs to another recruiter. Both read the same."""


class ActionRefused(Exception):
    """The action can't run in the current state; the message says why, for the recruiter."""


class BadArgs(Exception):
    """The action's arguments are missing or invalid; the message says which."""
