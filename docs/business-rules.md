# Business rules

These are proposed policies selected for the course project, not requirements imposed by the assignment beyond the listed capabilities and lifecycle modeling. IDs below are used in the test plan. Currency is EUR only, with nonnegative integer cents; clocks use UTC and can be replaced in tests.

## Identity and catalog

- **I1:** Registration requires a valid normalized email, a unique account per normalized address, and a password of at least 12 characters. Store password hashes, never plaintext. Authentication is required for customer operations; customers may access only their own cart, orders, cards and loyalty account. Catalog administration requires an administrator role. Recipient email does not confer account access.
- **C1:** Product denomination and selling price are positive. Only active products can be added or checked out. A change to price, denomination or active status increments the product version. Existing orders are unaffected.
- **C2:** Checkout compares each cart line's accepted version with the catalog's authoritative current version. If any differs, return a refreshed quote and require explicit acceptance. The validation instant defines the price cutoff: a subsequent catalog change does not invalidate an accepted quote. No stock scarcity is modeled for simulated digital cards.

## Ordering

- **O1:** An order has at least one line; quantities are positive integers and each recipient address is valid. Cart edits do not mutate an existing order.
- **O2:** Each order line records the agreed denomination, unit price, quantity and recipient. Subtotal = sum of unit price times quantity; payable = subtotal minus discount. Prices, quantities, recipients and the discount cannot change once placed.
- **O3:** Each checkout uses a stable order ID and idempotency key scoped to the customer; identical retries return the existing result, while reuse with a different payload is rejected. Prevent a second checkout of the same cart revision. Clear only the checked-out revision after placement.
- **O4:** The order begins PendingPayment, and is payable for 15 minutes after placement. At the deadline it is no longer confirmable. It moves to Paid only when an authoritative success for the expected amount and payment ID is accepted before the deadline. Failure, customer cancellation or expiry moves a pending order to Cancelled. No cancellation after Paid in this scope.
- **O5:** Paid becomes Fulfilled only after every expected card is delivered. Temporary issuance or delivery errors leave the order Paid and retryable; if a card expires before delivery, the order remains Paid with a visible fulfillment exception (manual resolution is outside scope). Duplicate notifications must not advance counts twice.

## Payment

- **P1:** Collect only the immutable payable amount and currency, using one payment attempt per order. A successful provider response must match both; never store real card credentials. The simulated gateway accepts a stable payment ID as its idempotency key.
- **P2:** A timeout or unknown result leaves Payment Pending; query/retry the same attempt, not a new charge. A definitive failure is terminal and cancels the order. The customer may create a new checkout to try again.
- **P3:** Success for an already cancelled/expired order is refunded, with a stable refund key. Refund failure leaves RefundPending and is retried. No cards or points are awarded for that order. Duplicate results and refund requests are idempotent. Contradictory provider terminal responses are reconciliation errors, not normal transitions.

## Gift cards

- **G1:** Issue only in response to OrderPaid. Exactly one GiftCard per (order item ID, unit index), enforced by a unique constraint. Generate a unique simulated code. Issuance retries return the original card.
- **G2:** A card is valid for 365 days from issuance; at or after expires_at it is expired even if a background job has not marked it yet. An expired card cannot be delivered or reactivated. Redemption by third-party merchants is out of scope.
- **G3:** Deliver only an issued, unexpired card to its stored recipient. A failed delivery leaves it Issued and retryable. Use a stable delivery key per card with the simulated email provider; retry does not issue another card. Never expose a code to unrelated users or logs.

## Loyalty

- **L1:** An account is lazily created for each customer. Earn floor(payable cents / 100) points after OrderPaid, exactly once per order. Points earned by a purchase are not available to discount that same purchase.
- **L2:** Redeem only whole blocks of 100 points, each worth 100 cents (EUR 1). The discount cannot exceed floor(subtotal cents / 5) (20%); reject invalid requests rather than silently adjust. Zero requested points means zero discount and no reservation. The payable amount stays positive.
- **L3:** Reserve requested points before order placement. Available = unspent balance minus active reservations. Reserve only if enough points are available, atomically within the LoyaltyAccount; concurrent requests cannot overspend.
- **L4:** A reservation belongs to one order ID. Consume it once on OrderPaid (subtract from balance); release it once on OrderCancelled or an abandoned checkout. Never independently expire a reservation for an order that might already have been paid. Reconcile from Ordering's authoritative status. An unplaced checkout must be recovered or aborted and its reservation released.
- **L5:** Consume reserved points and award newly earned points in a single LoyaltyAccount transaction on OrderPaid. A durable per-order outcome prevents duplicate consumption/awards. No ordinary refunds after accepted payment are supported; late-payment refunds occur before any OrderPaid event.
