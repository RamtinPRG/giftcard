# Loyalty Context

Loyalty is a Supporting Subdomain with a Domain Model because reservations,
consumption and earnings have a shared balance invariant. `LoyaltyAccount` is the
aggregate root; immutable `LedgerEntry` values record the current outcome of each
order. The ledger is an order-level history, not an append-only event store.

## Policies (L1–L5)

- Earn `payable_cents // 100` on accepted OrderPaid, exactly once per order.
- Redeem blocks of 100 points, each worth EUR 1. Reject a discount greater than
  `subtotal_cents // 5`, insufficient funds, or invalid points.
- Available points = balance minus active reservations. Reserving does not debit
  the balance. Settlement consumes the reservation and awards earnings atomically.
- Zero requested points creates no reservation. A paid order without redemption
  still records a consumed ledger entry with zero spent points. A cancellation
  without a reservation records a zero-point released tombstone, preventing an
  inconsistent later paid event from awarding points.
- A reservation has one order ID. Repeated identical reserve commands while
  reserved, repeated matching paid outcomes, and repeated releases are no-ops.
  Conflicting amounts, cross-account order IDs and contradictory terminal
  outcomes are rejected. Reservations never independently expire.

## Example

An account has 500 points. A EUR 10 purchase reserves 200 points (EUR 2), leaving
300 available and a balance of 500. Payment of EUR 8 consumes 200 points and
awards eight, leaving 308 available. Cancellation instead releases 200 points,
leaving all 500 available and awarding nothing.

## Integration and storage

`LoyaltyCommands` is the public port for Ordering and its coordinator. It exposes
`reserve(customer_id, order_id, points, subtotal)`,
`settle_paid(customer_id, order_id, reserved_points, payable)` and
`release(customer_id, order_id)`. These commands must receive authoritative
order IDs and terms; there are no public mutation endpoints. Step 10 will invoke
these commands from checkout intents and order events. Until then, ordinary
orders cannot redeem or earn points.

The `loyalty_accounts` table holds balances. `loyalty_ledger` has one record per
order ID, a foreign key within the context, reservation status, spent/reserved
points, earnings and monetary terms. The first statement of a mutation is an
insert-or-ignore of the account, acquiring SQLite's writer lock before reading.
Account and ledger changes commit together. There are no external calls inside
this transaction. The per-order row supplies durable deduplication; no Loyalty
outbox is needed yet because no other context consumes Loyalty events.

`GET /loyalty` exposes balance, reserved and available points for the authenticated
customer. `GET /loyalty/history` exposes that customer's order-level history.
Both are read-only; a missing account reads as zero with no history. The demo
loads a customer's ledger with the aggregate; a large production ledger would
require more scalable persistence and paginated queries.
