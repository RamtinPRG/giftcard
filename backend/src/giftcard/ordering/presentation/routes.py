"""Customer-facing Ordering API. Identity is consumed via its public principal."""

from dataclasses import asdict
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from giftcard.identity.contracts import Principal, Role
from giftcard.identity.routes import AuthenticatedPrincipal
from giftcard.ordering.application.service import (
    CartConflict,
    LineRequest,
    OrderingService,
    OrderNotFound,
    QuoteConflict,
)
from giftcard.ordering.domain.model import MAX_LINES, MAX_QUANTITY, Cart, Order
from giftcard.ordering.infrastructure.repository import line_data
from giftcard.shared.domain.errors import (
    DomainError,
    InvalidTransition,
    InvariantViolation,
)

router = APIRouter(tags=["ordering"])


class LineInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_id: UUID
    version: Annotated[StrictInt, Field(ge=1)]
    quantity: Annotated[StrictInt, Field(ge=1, le=MAX_QUANTITY)]
    recipient: Annotated[str, Field(min_length=1, max_length=320)]


class CartInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: Annotated[StrictInt, Field(ge=0)]
    lines: Annotated[list[LineInput], Field(max_length=MAX_LINES)]


class CheckoutInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: Annotated[StrictInt, Field(ge=0)]
    idempotency_key: Annotated[str, Field(min_length=1, max_length=128)]
    points: Annotated[StrictInt, Field(ge=0)] = 0


def get_ordering(request: Request) -> OrderingService:
    return cast(OrderingService, request.app.state.ordering)


Ordering = Annotated[OrderingService, Depends(get_ordering)]


def customer(principal: AuthenticatedPrincipal) -> Principal:
    if principal.role != Role.CUSTOMER:
        raise HTTPException(status_code=403, detail="Customer required")
    return principal


Customer = Annotated[Principal, Depends(customer)]


def _cart(cart: Cart) -> dict[str, object]:
    return {
        "revision": cart.revision,
        "lines": [line_data(x) for x in cart.lines],
        "subtotal_cents": cart.subtotal.cents,
        "currency": "EUR",
    }


def _order(order: Order) -> dict[str, object]:
    terms = order.terms
    return {
        "order_id": terms.order_id,
        "payment_id": terms.payment_id,
        "cart_revision": terms.cart_revision,
        "status": order.status.value,
        "lines": [line_data(x) for x in terms.lines],
        "subtotal_cents": terms.subtotal.cents,
        "discount_cents": terms.discount.cents,
        "payable_cents": terms.payable.cents,
        "reserved_points": terms.reserved_points,
        "currency": "EUR",
        "placed_at": terms.placed_at,
        "expires_at": terms.expires_at,
        "cancellation_reason": order.cancellation_reason,
        "delivered_units": len(order.delivered),
        "fulfillment_error": order.fulfillment_error,
    }


def _error(exc: DomainError) -> HTTPException:
    if isinstance(exc, OrderNotFound):
        return HTTPException(404, str(exc))
    if isinstance(exc, QuoteConflict):
        quotes = [
            dict(asdict(quote), product_id=str(quote.product_id))
            for quote in exc.quotes.values()
        ]
        return HTTPException(409, {"message": str(exc), "quotes": quotes})
    if isinstance(exc, (CartConflict, InvalidTransition)):
        return HTTPException(409, str(exc))
    if isinstance(exc, InvariantViolation):
        return HTTPException(422, str(exc))
    raise exc


@router.get("/cart")
def get_cart(principal: Customer, service: Ordering) -> dict[str, object]:
    return _cart(service.get_cart(principal.user_id))


@router.put("/cart")
def replace_cart(
    data: CartInput, principal: Customer, service: Ordering
) -> dict[str, object]:
    try:
        return _cart(
            service.replace_cart(
                principal.user_id,
                data.expected_revision,
                [
                    LineRequest(x.product_id, x.version, x.quantity, x.recipient)
                    for x in data.lines
                ],
            )
        )
    except DomainError as exc:
        raise _error(exc) from exc


@router.post("/orders/checkout", status_code=201)
def checkout(
    data: CheckoutInput, principal: Customer, service: Ordering
) -> dict[str, object]:
    try:
        return _order(
            service.checkout(
                principal.user_id,
                data.expected_revision,
                data.idempotency_key,
                data.points,
            )
        )
    except DomainError as exc:
        raise _error(exc) from exc


@router.get("/orders")
def list_orders(principal: Customer, service: Ordering) -> list[dict[str, object]]:
    return [_order(order) for order in service.list_orders(principal.user_id)]


@router.get("/orders/{order_id}")
def get_order(
    order_id: UUID, principal: Customer, service: Ordering
) -> dict[str, object]:
    try:
        return _order(service.get_order(principal.user_id, order_id))
    except DomainError as exc:
        raise _error(exc) from exc


@router.post("/orders/{order_id}/cancel")
def cancel_order(
    order_id: UUID, principal: Customer, service: Ordering
) -> dict[str, object]:
    try:
        return _order(service.cancel_order(principal.user_id, order_id))
    except DomainError as exc:
        raise _error(exc) from exc
