import pytest

from app import crypto


def test_seal_round_trip_and_purpose_separation() -> None:
    sealed = crypto.seal("sk-live-123")
    assert b"sk-live-123" not in sealed
    assert crypto.unseal(sealed) == "sk-live-123"
    with pytest.raises(crypto.Unsealable):
        crypto.unseal(sealed, purpose="oauth")


def test_tampered_seal_is_refused() -> None:
    sealed = bytearray(crypto.seal("value"))
    sealed[-5] ^= 1
    with pytest.raises(crypto.Unsealable):
        crypto.unseal(bytes(sealed))


def test_sign_and_verify() -> None:
    token = crypto.sign("unsubscribe|abc|123")
    assert crypto.verify(token) == "unsubscribe|abc|123"
    body, mac = token.rsplit(".", 1)
    assert crypto.verify(f"{body}.{'0' * len(mac)}") is None
    assert crypto.verify("not-a-token") is None
    assert crypto.verify("%%%.abc") is None
