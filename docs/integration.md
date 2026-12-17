# Context integration

Step 10 connects the six existing contexts. This document supersedes the
pre-integration limitations in the earlier context-specific design notes.
The deployment remains a single FastAPI application and one SQLite database.
Payment and email delivery are simulated, not real external services.

## Checkout coordination

A zero-point checkout is still one Ordering transaction: claim the cart
revision, validate Catalog quotes, create the order and its OrderPlaced event,
and clear the cart. For nonzero redemption, Ordering first validates the
accepted quotes and discount ceiling, then commits a checkout intent with
unique `(customer_id, cart_revision)` and `(customer_id, request_key)` keys,
stable order/payment IDs, immutable line snapshots, and requested points.

Ordering invokes the Loyalty reservation contract outside that transaction.
Once the reservation succeeds, a new Ordering transaction creates the order,
appends OrderPlaced, marks the intent placed, and clears the cart **only if**
its revision is still the accepted revision. A later cart edit is preserved.
The order's payment deadline starts at placement, not intent creation.

A transient interruption leaves the intent prepared; recovery retries using
its original ID. A definitive reservation rejection marks it aborted before
releasing points, advances the unchanged cart's revision without discarding
its contents, and requires a fresh checkout key. Release is retryable until
recorded as released. A placed intent cannot be aborted, and a released
Loyalty outcome cannot be reopened. Identical retries return the same order;
reusing a key with a different revision or point count is a conflict.

## At-least-once workflow

The composition layer connects the producer outboxes using a common versioned
envelope. It reads committed events, invokes consumers in their own
transactions, and acknowledges only after processing has completed. It never
updates another context's aggregate tables directly. Handler failures leave
events unacknowledged for replay. Completed handlers may run again, so their
business keys and state transitions enforce idempotency. No exactly-once
delivery guarantee is claimed.

| Event | Handler |
| --- | --- |
| OrderPlaced | Initialize Payment intent if the order remains payable |
| PaymentSucceeded | Ordering validates ID/amount/deadline, accepts payment or requests a late refund |
| PaymentFailed | Ordering cancels the pending order |
| OrderPaid | Loyalty consumes reservation and earns points; Cards issues and delivers every unit |
| OrderCancelled | Loyalty releases points; subsequent successful payment is refunded |
| GiftCardDelivered | Ordering records the distinct unit and fulfills only after all units arrive |
| GiftCardIssued / PaymentRefunded | Acknowledged facts with no additional consumers in this scope |

OrderPaid is published only on the first successful Ordering transition to
Paid. Loyalty and card fulfillment are independent consumers; even if one
fails, the other is attempted. If a delivery is temporarily unavailable,
OrderPaid remains pending and replay reuses existing cards and provider keys.
An expired, never-delivered unit records `fulfillment_error` on the paid order;
manual resolution is outside scope. An expired card previously delivered does
not invalidate fulfillment.

The recovery pass resumes prepared/aborted checkout intents, queries pending
payments, retries pending refunds, reconciles order deadlines and dispatches
committed events. The app lifespan starts one worker for the normal Uvicorn
entry point; it runs synchronous database operations off the event loop,
pauses 0.5 seconds between passes, and waits for its current pass at shutdown.
`create_app(..., run_worker=False)` (the factory default for deterministic
isolated tests) allows tests to call `app.state.workflow.tick()` directly.
Pass `run_worker=True` for a custom app entry point that needs automatic work.

The authoritative acceptance time is the time Ordering handles the payment
result. Success arriving at or after the 15-minute deadline cannot resurrect a
cancelled order. Its charge is compensated by a refund, with no cards or points
awarded. An unknown charge is never treated as a definitive failure merely
because its order expired; query the same provider key and compensate any
later success.

## API demonstration

Apply migration `0007_integration`, run `make backend`, log in as a customer,
put active, versioned products into `/cart`, and POST `/orders/checkout`.
Use `points: 0` initially, then POST `/orders/{order_id}/payment` with
`{"outcome": "success"}`. Poll GET `/orders/{order_id}` until fulfilled; read
`/cards`, `/loyalty`, and `/loyalty/history`. A later checkout may redeem
multiples of 100 points up to available points and 20% of subtotal. No public
endpoint grants points, issues cards, or requests a refund directly.

Payment and fulfillment are eventually consistent: the charge response may
arrive before the order advances to Paid/Fulfilled. Use GET order status as
the authoritative fulfillment result. A repeated payment request on an
accepted order returns the existing charge; a cancelled order is not payable.

## Scope and limitations

This is a local-course-project implementation, not a production queue or
payment system. It uses polling rather than a broker, scans pending records,
and retries without a persisted backoff/dead-letter queue. Configure the normal
entry point with one application worker. Persistent unexpected handler failures
are logged by event ID/type (without payloads) and require inspection; do not
mark a failing event published just to suppress retries. Outboxes and checkout
intents are retained for durability and auditability. The design intentionally
avoids cross-context transactions across simulated providers and Loyalty.

See `tests/integration/test_workflow.py` for successful purchase, loyalty
redemption, concurrent checkout, compensation, expiration, interrupted checkout,
provider retries, event replay, migration round-trip, and the automatic API
workflow tests.
