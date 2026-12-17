"""Read-only card API; issuance and delivery are internal commands."""

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from giftcard.cards.application.service import CardNotFound, CardService
from giftcard.cards.domain.model import CardStatus, GiftCard
from giftcard.ordering.presentation.routes import Customer

router = APIRouter(tags=["cards"])


def get_cards(request: Request) -> CardService:
    return cast(CardService, request.app.state.cards)


Cards = Annotated[CardService, Depends(get_cards)]


def _view(card: GiftCard) -> dict[str, object]:
    return {
        "gift_card_id": card.card_id,
        "order_id": card.terms.order_id,
        "product_id": card.terms.product_id,
        "denomination_cents": card.terms.denomination.cents,
        "currency": "EUR",
        "recipient": card.terms.recipient,
        "status": card.status.value,
        "code": card.code if card.status == CardStatus.DELIVERED else None,
        "issued_at": card.issued_at,
        "expires_at": card.expires_at,
        "delivered_at": card.delivered_at,
    }


@router.get("/cards")
def list_cards(
    principal: Customer, service: Cards, response: Response
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    return [_view(card) for card in service.list_cards(principal.user_id)]


@router.get("/cards/{card_id}")
def get_card(
    card_id: UUID, principal: Customer, service: Cards, response: Response
) -> dict[str, object]:
    try:
        card = service.get(card_id, principal.user_id)
    except CardNotFound as exc:
        raise HTTPException(404, "Gift card not found") from exc
    response.headers["Cache-Control"] = "no-store"
    return _view(card)
