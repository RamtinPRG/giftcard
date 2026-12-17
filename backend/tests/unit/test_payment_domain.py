from uuid import uuid4

import pytest

from giftcard.payment.domain.model import (
    GatewayResult,
    Outcome,
    Payment,
    PaymentStatus,
    PaymentTerms,
)
from giftcard.shared.domain.errors import InvalidTransition, InvariantViolation
from giftcard.shared.domain.money import Money


def terms() -> PaymentTerms:
    return PaymentTerms(uuid4(), uuid4(), uuid4(), Money(4900))


def result(t: PaymentTerms, outcome: Outcome) -> GatewayResult:
    return GatewayResult(t.payment_id, t.amount, outcome, "demo-reference")


def test_unknown_then_success_and_duplicate() -> None:
    t = terms()
    p = Payment(t)
    assert not p.record_result(result(t, Outcome.UNKNOWN))
    assert p.status == PaymentStatus.PENDING
    assert p.record_result(result(t, Outcome.SUCCESS))
    assert p.status == PaymentStatus.SUCCEEDED
    assert not p.record_result(result(t, Outcome.SUCCESS))
    assert not p.record_result(result(t, Outcome.UNKNOWN))
    with pytest.raises(InvalidTransition):
        p.record_result(result(t, Outcome.FAILURE))


def test_failure_is_terminal() -> None:
    t = terms()
    p = Payment(t)
    assert p.record_result(result(t, Outcome.FAILURE))
    assert not p.record_result(result(t, Outcome.FAILURE))
    with pytest.raises(InvalidTransition):
        p.record_result(result(t, Outcome.SUCCESS))
    with pytest.raises(InvalidTransition):
        p.request_refund()
    assert p.status == PaymentStatus.FAILED


def test_refund_lifecycle() -> None:
    t = terms()
    p = Payment(t)
    with pytest.raises(InvalidTransition):
        p.request_refund()
    with pytest.raises(InvalidTransition):
        p.confirm_refund()
    p.record_result(result(t, Outcome.SUCCESS))
    assert p.request_refund()
    assert p.status == PaymentStatus.REFUND_PENDING
    assert not p.request_refund()
    assert p.confirm_refund()
    assert not p.confirm_refund()
    assert not p.request_refund()
    assert not p.record_result(result(t, Outcome.SUCCESS))
    assert p.status == PaymentStatus.REFUNDED


def test_wrong_amount_id_and_reference_are_rejected() -> None:
    t = terms()
    p = Payment(t)
    for r in (
        GatewayResult(uuid4(), t.amount, Outcome.SUCCESS, "ref"),
        GatewayResult(t.payment_id, Money(1), Outcome.SUCCESS, "ref"),
        GatewayResult(t.payment_id, t.amount, Outcome.SUCCESS),
    ):
        with pytest.raises(InvariantViolation):
            p.record_result(r)
    assert p.status == PaymentStatus.PENDING
    with pytest.raises(InvariantViolation):
        PaymentTerms(uuid4(), uuid4(), uuid4(), Money(0))
