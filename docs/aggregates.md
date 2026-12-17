# Aggregates and state transitions

An aggregate is the consistency boundary for its own rules. The application persists the root and its owned data as a unit. Rich domain changes go through root methods, with conditional version checks or serialized SQLite writes for concurrency; other contexts refer to it by ID. The following are the implemented logical boundaries, not a requirement to use rich domain objects for simple CRUD.

| Context | Root | Owned data | Critical invariant |
| --- | --- | --- | --- |
| Identity | User | Email, password hash, role | Unique normalized email (database constraint across accounts) |
| Catalog | GiftCardProduct | Name, denomination, price, version, active | Positive amounts and versioned changes |
| Ordering | Cart | Cart lines, customer ID, revision | Valid quantities and recipients |
| Ordering | Order | Immutable order lines, payment ID, discount, deadline, delivered card keys | Fixed total; valid state transitions; delivery counted once |
| Payment | Payment | Order ID, amount, gateway key, result, refund state | One charge per order; legal refund lifecycle (payment ID is the stable provider key) |
| Cards | GiftCard | Order item ID, unit index, recipient, code, issue/expiry time, delivery state | One card per unit; no delivery after expiry |
| Loyalty | LoyaltyAccount | Customer ID, balance, reservations, per-order ledger | Available points never negative; each order finalized once |

Money is an immutable value object. Email addresses are validated strings, normalized at the relevant application boundary; there is no separate EmailAddress class. OrderItem is an internal entity identified by line ID; it is not independently writable. A points reservation is owned by LoyaltyAccount, not a separate aggregate. A checkout coordinator stores durable progress by order ID; it is an application workflow rather than a shared business aggregate.

## Order

| From | Trigger | To |
| --- | --- | --- |
| None | PlaceOrder with valid quote/reservation | PendingPayment |
| PendingPayment | Accept payment success before deadline | Paid |
| PendingPayment | Definitive failure / cancellation / deadline | Cancelled |
| Paid | All expected unit deliveries recorded | Fulfilled |

Cancelled and Fulfilled are terminal. Repeated notifications are no-ops when already processed; invalid transitions are rejected. Success arriving too late causes a refund, not a resurrection. Paid orders cannot be cancelled by customers.

## Payment

| From | Trigger | To |
| --- | --- | --- |
| None | Initiate payment | Pending |
| Pending | Gateway definitive success | Succeeded |
| Pending | Gateway definitive failure | Failed |
| Pending | Timeout / unknown | Pending |
| Succeeded | Refund requested for cancelled order | RefundPending |
| RefundPending | Refund confirmed | Refunded |
| RefundPending | Timeout / failure | RefundPending |

Failed and Refunded are terminal. The payment attempt and order use independent transaction boundaries. An order cancellation alone does not assert that a pending payment failed; reconcile any eventual success.

## Gift card

| From | Trigger | To |
| --- | --- | --- |
| None | Issuance requested after OrderPaid | PendingIssuance |
| PendingIssuance | Generate and persist unique code | Issued |
| Issued | Confirm delivery before expires_at | Delivered |
| Issued / Delivered | Deadline reached | Expired |

Issuance errors leave PendingIssuance; email errors leave Issued. Expiry is derived from the clock, with optional persisted transition. A successful email attempt whose result arrives after expiry cannot reactivate the card. Delivery and expiry are separate facts: preserve delivery timestamp even after expiry.

## Loyalty reservation

| From | Trigger | To |
| --- | --- | --- |
| None | Reserve affordable points | Reserved |
| Reserved | OrderPaid | Consumed |
| Reserved | OrderCancelled / checkout aborted | Released |

Terminal states cannot be reversed. Loyalty processes the OrderPaid outcome atomically with earnings and deduplicates all order outcomes.

A zero-point purchase does not reserve points. A paid order with no reservation still gets a consumed ledger outcome; cancellation without a reservation gets a released outcome to reject contradictory later events.
