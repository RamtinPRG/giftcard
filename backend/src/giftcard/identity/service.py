"""Identity use cases: transaction scripts with explicit transaction boundaries."""

from dataclasses import dataclass
from sqlite3 import IntegrityError as SQLiteIntegrityError

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from giftcard.identity.contracts import Principal, Role
from giftcard.identity.models import SessionRow, UserRow
from giftcard.identity.security import (
    DUMMY_HASH,
    hash_password,
    new_token,
    token_digest,
    verify_password,
)
from giftcard.shared.domain.clock import Clock, as_utc
from giftcard.shared.domain.errors import DomainError, InvariantViolation
from giftcard.shared.domain.identifiers import new_id
from giftcard.shared.infrastructure.database import transaction

SESSION_TTL_SECONDS = 3600
_email_adapter: TypeAdapter[EmailStr] = TypeAdapter(EmailStr)


class DuplicateEmail(DomainError):
    pass


class InvalidCredentials(DomainError):
    pass


def normalize_email(value: str) -> str:
    candidate = value.strip()
    if len(candidate) > 320 or "<" in candidate or ">" in candidate:
        raise InvariantViolation("Invalid email address")
    try:
        return str(_email_adapter.validate_python(candidate)).casefold()
    except ValidationError as exc:
        raise InvariantViolation("Invalid email address") from exc


@dataclass(frozen=True, slots=True)
class AccessToken:
    token: str
    expires_in: int


class IdentityService:
    def __init__(self, factory: sessionmaker[Session], clock: Clock) -> None:
        self._factory = factory
        self._clock = clock

    def _now(self) -> int:
        return int(as_utc(self._clock.now()).timestamp())

    def register(
        self, email: str, password: str, *, role: Role = Role.CUSTOMER
    ) -> Principal:
        normalized = normalize_email(email)
        password_hash = hash_password(password)
        user_id = new_id()
        try:
            with transaction(self._factory) as session:
                session.add(
                    UserRow(
                        id=user_id,
                        email=normalized,
                        password_hash=password_hash,
                        role=role.value,
                    )
                )
        except IntegrityError as exc:
            # The database uniqueness constraint also protects concurrent signup.
            if (
                isinstance(exc.orig, SQLiteIntegrityError)
                and str(exc.orig) == "UNIQUE constraint failed: identity_users.email"
            ):
                raise DuplicateEmail("Email is already registered") from exc
            raise
        return Principal(user_id, role)

    def login(self, email: str, password: str) -> AccessToken:
        try:
            normalized = normalize_email(email)
        except InvariantViolation as exc:
            raise InvalidCredentials("Invalid credentials") from exc
        with self._factory() as session:
            user = session.scalar(select(UserRow).where(UserRow.email == normalized))
            user_id = user.id if user else None
            stored = user.password_hash if user else DUMMY_HASH
        # Do expensive hashing outside any SQLite transaction.
        valid = verify_password(password, stored)
        if not valid or user_id is None:
            raise InvalidCredentials("Invalid credentials")
        token = new_token()
        now = self._now()
        with transaction(self._factory) as session:
            session.execute(delete(SessionRow).where(SessionRow.expires_at <= now))
            session.add(
                SessionRow(
                    digest=token_digest(token),
                    user_id=user_id,
                    expires_at=now + SESSION_TTL_SECONDS,
                )
            )
        return AccessToken(token, SESSION_TTL_SECONDS)

    def authenticate(self, token: str) -> Principal:
        if len(token) != 43 or not token.isascii():
            raise InvalidCredentials("Invalid credentials")
        with self._factory() as session:
            user = session.scalar(
                select(UserRow)
                .join(SessionRow, SessionRow.user_id == UserRow.id)
                .where(
                    SessionRow.digest == token_digest(token),
                    SessionRow.expires_at > self._now(),
                )
            )
            if user is None:
                raise InvalidCredentials("Invalid credentials")
            return Principal(user.id, Role(user.role))

    def logout(self, token: str) -> None:
        with transaction(self._factory) as session:
            session.execute(
                delete(SessionRow).where(SessionRow.digest == token_digest(token))
            )
