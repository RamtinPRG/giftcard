"""Local operator CLI; never expose administrator creation as public signup."""

import argparse
from getpass import getpass

from giftcard.config import Settings
from giftcard.identity.contracts import Role
from giftcard.identity.service import IdentityService
from giftcard.shared.domain.clock import SystemClock
from giftcard.shared.domain.errors import DomainError
from giftcard.shared.infrastructure.database import (
    create_database_engine,
    create_session_factory,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Create an administrator account")
    parser.add_argument("email")
    args = parser.parse_args()
    password = getpass("Password (at least 12 characters): ")
    if password != getpass("Confirm password: "):
        parser.error("Passwords do not match")
    engine = create_database_engine(Settings())
    try:
        service = IdentityService(create_session_factory(engine), SystemClock())
        try:
            principal = service.register(args.email, password, role=Role.ADMIN)
        except DomainError as exc:
            parser.error(str(exc))
        print(f"Administrator created: {principal.user_id}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
