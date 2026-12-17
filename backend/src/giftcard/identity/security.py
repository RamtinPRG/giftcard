"""Replaceable password and bearer-token primitives for the local demo."""

from hashlib import scrypt, sha256
from hmac import compare_digest
from secrets import token_bytes, token_urlsafe

from giftcard.shared.domain.errors import InvariantViolation

# OWASP's scrypt parameter set (32 MiB, three parallelization units).
_N = 2**15
_R = 8
_P = 3
_MAXMEM = 64 * 1024 * 1024
# A missing account still incurs the cost of a password verification.
DUMMY_HASH = f"scrypt${'00' * 16}${'00' * 32}"


def validate_password(password: str) -> None:
    if not 12 <= len(password) <= 256:
        raise InvariantViolation("Password must contain 12 to 256 characters")
    try:
        password.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise InvariantViolation("Invalid password encoding") from exc


def _derive(password: str, salt: bytes) -> bytes:
    return scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_N,
        r=_R,
        p=_P,
        maxmem=_MAXMEM,
        dklen=32,
    )


def hash_password(password: str) -> str:
    validate_password(password)
    salt = token_bytes(16)
    return f"scrypt${salt.hex()}${_derive(password, salt).hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        validate_password(password)
        algorithm, salt_hex, digest_hex = stored.split("$")
        salt, expected = bytes.fromhex(salt_hex), bytes.fromhex(digest_hex)
        if algorithm != "scrypt" or len(salt) != 16 or len(expected) != 32:
            return False
        return compare_digest(_derive(password, salt), expected)
    except ValueError, InvariantViolation:
        return False


def new_token() -> str:
    return token_urlsafe(32)


def token_digest(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()
