from datetime import datetime
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from giftcard.ordering.domain.events import OrderCancelled, OrderPaid, OrderPlaced
from giftcard.ordering.domain.model import Cart, Line, Order, OrderStatus, OrderTerms
from giftcard.ordering.infrastructure.models import CartRow, OrderingEventRow, OrderRow
from giftcard.shared.domain.money import Money


def line_data(line: Line) -> dict[str, object]:
    return {
        "order_item_id": str(line.item_id),
        "product_id": str(line.product_id),
        "version": line.version,
        "unit_price_cents": line.unit_price.cents,
        "denomination_cents": line.denomination.cents,
        "quantity": line.quantity,
        "recipient": line.recipient,
    }


def load_line(data: dict[str, object]) -> Line:
    return Line(
        UUID(cast(str, data["order_item_id"])),
        UUID(cast(str, data["product_id"])),
        cast(int, data["version"]),
        Money(cast(int, data["unit_price_cents"])),
        Money(cast(int, data["denomination_cents"])),
        cast(int, data["quantity"]),
        cast(str, data["recipient"]),
    )


def read_cart(session: Session, customer_id: UUID) -> Cart:
    row = session.get(CartRow, customer_id)
    if row is None:
        return Cart(customer_id)
    return Cart(customer_id, row.revision, tuple(load_line(line) for line in row.lines))


def lock_cart(session: Session, customer_id: UUID) -> Cart:
    # First statement is a write: acquire SQLite's writer lock before reading.
    # Avoid WAL read-to-write upgrades. No external provider calls under this lock.
    session.execute(
        insert(CartRow)
        .values(customer_id=customer_id, revision=0, lines=[])
        .on_conflict_do_nothing(index_elements=[CartRow.customer_id])
    )
    return read_cart(session, customer_id)


def save_cart(session: Session, cart: Cart) -> None:
    row = session.get(CartRow, cart.customer_id)
    assert row is not None
    row.revision = cart.revision
    row.lines = [line_data(line) for line in cart.lines]


def load_order(row: OrderRow) -> Order:
    terms = OrderTerms(
        row.id,
        row.customer_id,
        row.payment_id,
        row.cart_revision,
        tuple(load_line(line) for line in row.lines),
        datetime.fromisoformat(row.placed_at),
        Money(row.discount_cents),
        row.reserved_points,
    )
    return Order(
        terms,
        OrderStatus(row.status),
        row.cancellation_reason,
        {(UUID(cast(str, key[0])), cast(int, key[1])) for key in row.delivered},
        row.fulfillment_error,
    )


def save_new_order(session: Session, order: Order, request_key: str) -> None:
    terms = order.terms
    session.add(
        OrderRow(
            id=terms.order_id,
            customer_id=terms.customer_id,
            payment_id=terms.payment_id,
            cart_revision=terms.cart_revision,
            request_key=request_key,
            placed_at=terms.placed_at.isoformat(),
            lines=[line_data(x) for x in terms.lines],
            discount_cents=terms.discount.cents,
            reserved_points=terms.reserved_points,
            status=order.status.value,
            cancellation_reason=None,
            delivered=[],
        )
    )


def save_state(row: OrderRow, order: Order) -> None:
    row.status = order.status.value
    row.fulfillment_error = order.fulfillment_error
    row.cancellation_reason = order.cancellation_reason
    row.delivered = [[str(item), index] for item, index in sorted(order.delivered)]


def by_request(
    session: Session, customer_id: UUID, request_key: str
) -> OrderRow | None:
    return session.scalar(
        select(OrderRow).where(
            OrderRow.customer_id == customer_id, OrderRow.request_key == request_key
        )
    )


def append_event(
    session: Session, event: OrderPlaced | OrderPaid | OrderCancelled
) -> None:
    terms = event.terms
    payload: dict[str, object] = {
        "order_id": str(terms.order_id),
        "customer_id": str(terms.customer_id),
        "payment_id": str(terms.payment_id),
    }
    if isinstance(event, OrderPlaced):
        payload.update(
            payable_cents=terms.payable.cents,
            currency="EUR",
            expires_at=terms.expires_at.isoformat(),
        )
    elif isinstance(event, OrderPaid):
        payload.update(
            payable_cents=terms.payable.cents,
            currency="EUR",
            reserved_points=terms.reserved_points,
            lines=[line_data(line) for line in terms.lines],
        )
    else:
        payload["reason"] = event.reason
    session.add(
        OrderingEventRow(
            event_id=event.event_id,
            aggregate_id=terms.order_id,
            event_type=type(event).__name__,
            schema_version=1,
            occurred_at=event.occurred_at.isoformat(),
            payload=payload,
            published_at=None,
        )
    )
