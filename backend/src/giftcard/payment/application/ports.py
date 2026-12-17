"""Replaceable payment-provider port. No real payment processing is used."""

from typing import Protocol
from uuid import UUID

from giftcard.payment.domain.model import GatewayResult, Outcome, PaymentTerms
from giftcard.shared.domain.money import Money


class PaymentGateway(Protocol):
    def charge(self, terms: PaymentTerms, outcome: Outcome) -> GatewayResult: ...

    def query(self, terms: PaymentTerms) -> GatewayResult: ...

    def refund(self, payment_id: UUID, amount: Money) -> bool: ...
