"""Helpers shared by the tests (fixtures live in conftest.py)."""

from httpx import AsyncClient

from app.auth import SESSION_COOKIE, mint_session
from app.tables import User

PASSWORD = "correct horse battery"


def sign_in(client: AsyncClient, user: User) -> None:
    """Give `client` a session cookie for `user`, as a successful sign-in would."""
    client.cookies.set(SESSION_COOKIE, mint_session(user))
