# Use cases

| Actor | Use case | Owner | Expected result |
| --- | --- | --- | --- |
| Visitor | Register / log in | Identity | Authenticated principal |
| Visitor | Browse active products | Catalog | Current offers and versions |
| Administrator | Maintain catalog | Catalog | Versioned product updates |
| Customer | Add, edit or remove cart items | Ordering | Updated cart revision |
| Customer | Review checkout and apply points | Ordering + Loyalty | Accepted quote and reserved discount |
| Customer | Place order | Ordering | Fixed order total and payment deadline |
| Customer | Simulate payment | Payment | Definitive success/failure or pending outcome |
| Customer | Cancel pending order | Ordering | Cancellation and eventual points release |
| Customer | View orders and their cards | Ordering + Cards | Own purchase and delivery status |
| Customer | View loyalty balance/history | Loyalty | Own points and reservations |
| Dispatcher | Issue and deliver cards | Cards | One simulated card per purchased unit |
| Dispatcher | Reconcile expired orders and late payments | Ordering + Payment | Cancelled order and refund if needed |

## Main purchase scenario

1. Authenticate and select products, quantities and recipient emails. Retrieve current price versions.
2. Checkout validates cart revision, product versions, activity and requested points. If prices changed, return refreshed quotes; no charge or order is created.
3. For nonzero redemption, persist a checkout intent with stable order ID and request key, uniquely claim the customer/cart revision, and allocate a stable payment ID; reserve points if requested. The prepared intent is sufficient to replay a reservation using its stable order ID. If placement fails, retry the same intent or durably abort and release points. Do not allow recovery to place an aborted checkout. A crashed coordinator must recover from persisted intent and reservation state.
4. Place Order with the accepted immutable price snapshot and fixed payment deadline; persist OrderPlaced atomically. Clear the checked-out cart revision in the placement transaction, only if it still matches. A zero-point checkout uses one Ordering transaction without a separate intent.
5. Payment creates a Pending attempt using the agreed amount and stable payment ID. A user selects a simulated outcome; a timeout keeps the attempt pending. Payment records the outcome and publishes PaymentSucceeded or PaymentFailed.
6. Ordering accepts successful payment only while PendingPayment and before its deadline, then publishes OrderPaid. If cancellation/expiry won the race, request an idempotent refund instead. A failure cancels a pending order. OrderCancelled releases points.
7. Cards issues one simulated card per expected unit and delivers each by simulated email. Loyalty consumes reserved points and awards points for the payable amount. These handlers are independent and retryable.
8. Ordering records each unique GiftCardDelivered notification. Once all expected units are delivered, the order becomes Fulfilled.

## Integration contracts

Version 1 DTOs/events use UUID identifiers, integer cents, `EUR`, UTC timestamps and a unique event ID. The event envelope includes `event_id`, `event_type`, `schema_version`, `occurred_at`, `aggregate_id`, and `payload`. Contracts expose only required data; no password hashes or gift card codes appear in events.

| Name | Payload (in addition to envelope) |
| --- | --- |
| GetPriceQuotes | product IDs -> price_cents, denomination_cents, active, version, currency |
| ReservePoints | order_id, customer_id, points, subtotal_cents -> reserved_points, discount_cents |
| OrderPlaced | order_id, payment_id, customer_id, payable_cents, currency, expires_at |
| PaymentSucceeded / PaymentFailed | payment_id, order_id, amount_cents, currency, provider reference (if available) |
| OrderPaid | order_id, customer_id, payable_cents, currency, reserved_points, immutable order line snapshots |
| OrderCancelled | order_id, customer_id, payment_id, reason |
| RequestRefund (internal command) | payment_id, order_id; payment ID is the stable refund key |
| GiftCardDelivered | order_id, order_item_id, unit_index, gift_card_id |

A line snapshot includes order_item_id, product_id, denomination_cents, unit_price_cents, quantity and recipient. Recipient addresses are sensitive; restrict outbox and logs appropriately. The dispatcher releases points on OrderCancelled. Pending payments are reconciled independently; order cancellation does not imply provider failure. Ordering requests refund when a late success is detected. Do not publish OrderPaid for a cancelled order.

## Acceptance test plan

These are the acceptance scenarios established before implementation. See [verification](verification.md) for their corresponding test files and local verification steps.

| Rules | Scenario | Expected |
| --- | --- | --- |
| I1 | Duplicate normalized email; access another user's order | Reject both |
| C1/C2 | Price changes before checkout validation | Return fresh quote, no order |
| O1 | Empty order or zero quantity | Reject |
| O2 | Price changes after order placement | Stored total unchanged |
| O3 | Repeat checkout with same key; reuse key with different payload | Same order; reject conflicting payload |
| O4/P3 | Success accepted exactly at deadline, or after cancellation | No OrderPaid; refund |
| P1/P2 | Timeout then same-key retry | One charge, same attempt |
| P2 | Definitive payment failure | Order cancelled, no card issuance |
| G1 | Repeated OrderPaid, quantity three | Exactly three unique cards |
| G2/G3 | Delivery failure then retry; expired card | Same card delivered once; reject expired delivery |
| O5 | Duplicate delivery notification | Count only once; fulfill only after all distinct units |
| L1/L5 | Duplicate OrderPaid | Earn and consume once |
| L2/L3 | Invalid block, excessive discount or insufficient points | Reject without mutation |
| L3 | Two concurrent reservations competing for points | No negative available balance |
| L4 | Checkout abort or OrderCancelled | Release once |
| Reliability | Crash after local commit, before event handling | Outbox retries; consumer deduplicates |

Use pure unit tests for aggregate methods and fake-clock tests at deadline boundaries, repository/integration tests for unique constraints and concurrency, and end-to-end tests for successful checkout, failure, late refund and delivery retry. External gateway and email ports must be replaceable by deterministic fakes.
