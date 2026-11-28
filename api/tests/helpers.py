"""Helpers shared by the tests (fixtures live in conftest.py)."""

from httpx import AsyncClient

from app.auth import mint_dev_token
from app.tables import User


def token_for(user: User) -> str:
    return mint_dev_token(user.email, user.name)


def sign_in(client: AsyncClient, user: User) -> None:
    """Send a development bearer token for `user` on every request `client` makes."""
    client.headers["Authorization"] = f"Bearer {token_for(user)}"
