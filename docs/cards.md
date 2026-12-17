# Cards Context

Cards is a core subdomain. Its `GiftCard` aggregate owns issuance, delivery and
expiration; Catalog owns the offer and Ordering owns the purchased snapshot.
The pure domain uses `CardTerms` to identify one purchased unit. An order line
with quantity three yields three separate cards, with zero-based unit indices.
The dispatcher will translate trusted `OrderPaid` line snapshots into these
terms in Step 10. No customer-facing issue or delivery command exists.

## Lifecycle and invariants

- G1: `request_issuance` creates a durable PendingIssuance intent. The unique
  constraint on `(order_item_id, unit_index)` prevents duplicate cards. Repeated
  identical requests return the existing card; inconsistent terms are rejected.
  `issue` generates a random simulated code once, commits it with Issued state
  and an outbox event. The code is unique by a database constraint; an unlikely
  collision rolls back issuance and the persisted intent remains retryable.
- G2: validity is 365 days from issuance, not from checkout or delivery. At the
  exact expiration instant, a card is expired even if the stored row has not
  been updated. Reads derive expiry; issue/deliver retries persist it. No
  reactivation. A delivered card retains its delivery timestamp after expiry.
- G3: delivery uses the recipient in the purchased snapshot. The application
  checks validity before and after the provider call. If the result arrives
  after expiry, the card is expired, not delivered; no delivery event is emitted.
  Temporary failures/timeouts leave the card issued and retryable. There is no
  real gift card redemption or email transport in this local demo.

## Provider boundary

`EmailDelivery.deliver(card_id, recipient, code, expires_at) -> bool` is a port.
The adapter must treat the stable card ID as its idempotency key and not send an
expired code. The simulated provider commits one receipt in an independent
transaction; it stores a digest of the code, not a second plaintext copy. A
retry after a provider commit uses the same ID and code. No Cards transaction
is held during the provider call. A real email adapter would need equivalent
idempotency guarantees. A timeout is not proof of failure.

## Integration contracts

Version 1 `GiftCardIssued` and `GiftCardDelivered` outbox events contain
`gift_card_id`, `order_id`, `order_item_id`, and `unit_index`. They exclude codes
and recipient addresses. State and events commit atomically. Step 10 will
consume `OrderPaid` to issue cards and `GiftCardDelivered` to record fulfillment;
repeated deliveries are safe. Automatic retries and a visible fulfillment
exception for a card expired before delivery will be implemented in Step 10.

## HTTP

- `GET /cards`: current customer's cards.
- `GET /cards/{card_id}`: owned card or 404.

Both require a customer principal. The recipient address is not proof of
ownership. Codes are visible only to the purchasing customer for delivered,
unexpired cards. Responses use `Cache-Control: no-store`; no code is included in
logs or events by this context. The codes are simulated, stored in the cards
DB, and have no value outside the demo. Production storage would require further
security controls, including encryption and restricted database access.

## Persistence and testing

The tables are `cards_gift_cards`, `cards_simulated_delivery`, `cards_outbox`.
Unit tests cover lifecycle invariants and the expiration boundary. Integration
tests cover unique issuance, concurrency, timeout/restart recovery, no delivery
at expiry, ownership, schema consistency and rollback of the migration.
