from dataclasses import replace
from uuid import uuid4

import pytest

from giftcard.ordering.domain.model import Line
from giftcard.shared.domain.errors import InvariantViolation
from giftcard.shared.domain.money import Money


@pytest.mark.parametrize(
    "recipient", ["a@b@c.example", "@example.com", "a@", "a b@example.com", ""]
)
def test_line_rejects_malformed_recipient(recipient: str) -> None:
    line = Line(uuid4(), uuid4(), 1, Money(100), Money(100), 1, "a@example.com")
    with pytest.raises(InvariantViolation):
        replace(line, recipient=recipient)
