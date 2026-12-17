"""Authenticated read-only Loyalty API; mutations are internal commands."""

from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request, Response

from giftcard.loyalty.application.service import LoyaltyService
from giftcard.ordering.presentation.routes import Customer

router = APIRouter(tags=["loyalty"])


def get_loyalty(request: Request) -> LoyaltyService:
    return cast(LoyaltyService, request.app.state.loyalty)


Loyalty = Annotated[LoyaltyService, Depends(get_loyalty)]


@router.get("/loyalty")
def get_account(
    principal: Customer, service: Loyalty, response: Response
) -> dict[str, int]:
    account = service.get_account(principal.user_id)
    response.headers["Cache-Control"] = "no-store"
    return {
        "balance": account.balance,
        "reserved_points": account.reserved,
        "available_points": account.available,
    }


@router.get("/loyalty/history")
def history(
    principal: Customer, service: Loyalty, response: Response
) -> list[dict[str, object]]:
    account = service.get_account(principal.user_id)
    response.headers["Cache-Control"] = "no-store"
    return [
        {
            "order_id": entry.order_id,
            "points": entry.points,
            "earned_points": entry.earned,
            "status": entry.status.value,
            "subtotal_cents": entry.subtotal.cents if entry.subtotal else None,
            "payable_cents": entry.payable.cents if entry.payable else None,
        }
        for entry in reversed(list(account.entries.values()))
    ]
