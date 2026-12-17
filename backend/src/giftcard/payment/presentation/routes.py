"""Customer-facing simulated payment API. No real card credentials accepted."""

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from giftcard.ordering.application.service import OrderNotFound
from giftcard.ordering.presentation.routes import Customer, Ordering
from giftcard.payment.application.service import PaymentNotFound, PaymentService
from giftcard.payment.domain.model import Outcome, Payment, PaymentTerms
from giftcard.shared.domain.errors import InvalidTransition, InvariantViolation

router = APIRouter(tags=["payment"])


class SimulationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: Outcome


def get_payment(request: Request) -> PaymentService:
    return cast(PaymentService, request.app.state.payment)


Payments = Annotated[PaymentService, Depends(get_payment)]


def _view(payment: Payment) -> dict[str, object]:
    return {
        "payment_id": payment.terms.payment_id,
        "order_id": payment.terms.order_id,
        "amount_cents": payment.terms.amount.cents,
        "currency": payment.terms.amount.currency,
        "status": payment.status.value,
    }


@router.post("/orders/{order_id}/payment")
def simulate_payment(
    order_id: UUID,
    data: SimulationInput,
    principal: Customer,
    ordering: Ordering,
    service: Payments,
) -> dict[str, object]:
    try:
        request = ordering.get_payment_request(principal.user_id, order_id)
        if not request.payable:
            if request.accepted:
                return _view(service.get(request.payment_id, principal.user_id))
            raise HTTPException(409, "Order is not payable")
        terms = PaymentTerms(
            request.payment_id, request.order_id, request.customer_id, request.amount
        )
        return _view(service.simulate(terms, data.outcome))
    except (OrderNotFound, PaymentNotFound) as exc:
        raise HTTPException(404, "Order or payment not found") from exc
    except (InvalidTransition, InvariantViolation) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/payments/{payment_id}")
def payment_status(
    payment_id: UUID, principal: Customer, service: Payments
) -> dict[str, object]:
    try:
        return _view(service.get(payment_id, principal.user_id))
    except PaymentNotFound as exc:
        raise HTTPException(404, "Payment not found") from exc
