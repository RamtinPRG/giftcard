# Payment Context

Payment owns the charge attempt, provider result and refund lifecycle (P1–P3).
A customer selects a simulated outcome; no card number, real funds or real
provider are involved. A Payment has immutable terms (order, payment, customer,
amount), and mutable status. There is one attempt per order. Its ID is the stable
provider charge key; the same ID in the provider's separate refund operation
identifies the single permitted full refund.

## API

- `POST /orders/{order_id}/payment` with `{"outcome": "success"}`, `failure`,
  or `unknown`. Customer-only; ownership, deadline and status are checked by
  Ordering. Amount and payment ID come from the authoritative order, never the
  HTTP body. Unknown is retryable using the same payment ID. A definitive result
  is immutable. No fresh charge on a non-payable order.
- `GET /payments/{payment_id}` returns the customer's own attempt, or 404.
- Refund is an internal command, not a public endpoint. A caller in the future
  integration coordinator must verify cancellation or expiration.

## Lifecycle and failure recovery

The PaymentService persists the intent before calling the gateway. The gateway
commits its simulated result in a separate transaction, using a stable key and
remembering the first definitive outcome across restarts. A timeout leaves the
attempt pending. `reconcile(payment_id)` queries the gateway and records the
result. No transaction is held across gateway calls. An atomic first write
serializes updates; only the first terminal transition emits PaymentSucceeded or
PaymentFailed to `payment_outbox`. The envelope follows the Step 2 contract.
A refund persists RefundPending before the gateway call and stays retryable if
that call fails or times out. Confirmation emits PaymentRefunded exactly once.

## Integration boundary

The public Ordering PaymentRequest is an immutable snapshot. The route uses the
Ordering service to validate the order, then delegates to Payment. Payment never
reads Ordering tables or mutates an Order. Cancellation can race with a charge;
Ordering must decide whether to accept the result or request a refund. In this
step outbox records are durable but not dispatched: an order may remain pending
while Payment is succeeded or failed. Step 10 will wire OrderPlaced,
PaymentSucceeded/Failed, and late-refund handling, including scheduled recovery.
The simulated gateway is durable but not a real external service. Its port can be
replaced by deterministic test doubles. Tests cover ownership, exact amounts,
terminal transitions, retries, concurrent outcomes, recovery, refunds and schema.
