import pytest

from app import crypto


def test_password_hash_round_trip() -> None:
    stored = crypto.hash_password("hunter2hunter2")
    assert stored.startswith("scrypt$")
    assert crypto.verify_password("hunter2hunter2", stored)
    assert not crypto.verify_password("hunter3hunter3", stored)


@pytest.mark.parametrize("stored", ["", "scrypt$zz$00", "bcrypt$00$00", "scrypt$00"])
def test_a_malformed_hash_is_a_failed_check(stored: str) -> None:
    assert not crypto.verify_password("anything", stored)


def test_seal_round_trip_and_purpose_separation() -> None:
    sealed = crypto.seal("sk-live-123")
    assert b"sk-live-123" not in sealed
    assert crypto.unseal(sealed) == "sk-live-123"
    with pytest.raises(crypto.Unsealable):
        crypto.unseal(sealed, purpose="session")


def test_tampered_seal_is_refused() -> None:
    sealed = bytearray(crypto.seal("value"))
    sealed[-5] ^= 1
    with pytest.raises(crypto.Unsealable):
        crypto.unseal(bytes(sealed))


def test_sign_and_verify() -> None:
    token = crypto.sign("verify|abc|123")
    assert crypto.verify(token) == "verify|abc|123"
    body, mac = token.rsplit(".", 1)
    assert crypto.verify(f"{body}.{'0' * len(mac)}") is None
    assert crypto.verify("not-a-token") is None
    assert crypto.verify("%%%.abc") is None
