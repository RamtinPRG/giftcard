import pytest

from giftcard.identity.security import hash_password, verify_password
from giftcard.identity.service import normalize_email
from giftcard.shared.domain.errors import InvariantViolation


def test_password_hashes_are_salted_and_verifiable() -> None:
    password = "a secure test password"
    first = hash_password(password)
    second = hash_password(password)
    assert first != second
    assert password not in first
    assert verify_password(password, first)
    assert not verify_password("a different password", first)
    assert not verify_password(password, "malformed")


@pytest.mark.parametrize("password", ["short", "a" * 257])
def test_invalid_password_length(password: str) -> None:
    with pytest.raises(InvariantViolation):
        hash_password(password)


def test_normalized_email() -> None:
    assert normalize_email("  Alice@EXAMPLE.COM  ") == "alice@example.com"


@pytest.mark.parametrize("email", ["not-an-email", "Alice <alice@example.com>"])
def test_invalid_email(email: str) -> None:
    with pytest.raises(InvariantViolation):
        normalize_email(email)
