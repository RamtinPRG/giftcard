# Ordering Context (Step 6)

Ordering implements the Cart and Order aggregates. Its pure domain module uses
immutable line and commercial-term snapshots, Money, UUIDs, and an injected clock.
The application service orchestrates a Catalog `PriceQuoteReader` and an Ordering
repository. SQLite-specific transaction/row mapping lives in infrastructure;
the application service currently uses the shared SQLAlchemy transaction helper
rather than an additional generic unit-of-work interface.

## API

All endpoints require a customer bearer token (admins are not customers in this
implementation). Resource ownership comes from the authenticated Principal.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/cart` | Current cart, including its revision and subtotal |
| PUT | `/cart` | Replace all cart lines with explicitly accepted quote versions |
| POST | `/orders/checkout` | Place order for current revision; idempotent retry |
| GET | `/orders` | List own orders |
| GET | `/orders/{order_id}` | Retrieve own order |
| POST | `/orders/{order_id}/cancel` | Cancel a pending order |

Cart PUT body: `{"expected_revision": 0, "lines": [{"product_id": "<uuid>",
"version": 1, "quantity": 2, "recipient": "recipient@example.com"}]}`.
Use an empty lines array to clear the cart. A fresh cart starts at revision 0.
A cart accepts at most 100 lines, each with a quantity from 1 to 100. Recipient
addresses are validated at the application boundary and preserve local-part case.

Checkout body: `{"expected_revision": 1, "idempotency_key": "<unique request key>",
"points": 0}`. Keep the same key and revision when retrying a request. Nonzero
points are explicitly rejected until the Loyalty context is connected.

Price or availability changes return 409 with current quote details (if the
products still exist); the client must review and replace the cart with newly
accepted versions. A stale cart revision also returns 409. Invalid input returns
422. An order belonging to another customer returns 404.

## Transaction and concurrency design

A cart write/checkout takes the SQLite writer lock with an insert-on-conflict
as its first statement. It then reads the cart revision and checks the stable
request key. Catalog supplies a consistent batch read through its public contract;
there are no external provider calls during the write transaction. The accepted
cart snapshots are authoritative at that cutoff. Checkout with zero points
creates immutable order terms, clears the checked-out cart revision, and appends
OrderPlaced to `ordering_outbox` in the same commit. The order and payment IDs
are allocated once per committed checkout. Unique constraints on customer/revision
and customer/request key prevent duplicate orders. A retry of the same key and
revision returns the existing order, including its current lifecycle state.

The repository stores aggregate-local line and delivery collections as JSON,
not separate independently writable entities. Monetary values remain integer
cents; UTC ISO timestamps preserve subsecond precision. Unit indices are zero-based.
No cross-context foreign keys or ORM relationships are used.

## Lifecycle and integration status

A pending order expires at the exact 15-minute boundary. Reads of orders and
cancellation currently reconcile expiry lazily, appending OrderCancelled once.
The pure Order aggregate also checks payment ID, amount and deadline before
accepting payment and deduplicates unit delivery notifications. Those operations
are deliberately not exposed via customer HTTP endpoints. The Payment and Cards
contexts will drive them through integration handlers, not customer-supplied
payment confirmations. Automatic deadline reconciliation and late-payment refunds
will be implemented in later steps.

The durable outbox contains version-1 envelopes for OrderPlaced and OrderCancelled.
The dispatcher and consumer idempotency, paid/delivery event handling, durable
checkout coordination with points reservations and actual simulated payments are
not implemented in this step. Orders remain pending or cancelled through the API.

## Verification

Run `make test-backend`, `make check`, and `make migrate`. Migration
`0003_ordering` creates the three Ordering tables. Unit tests cover the pure
aggregate invariants. Integration tests exercise actual HTTP requests, the
Catalog contract, isolation, expiry, outbox records, duplicate checkout and
schema upgrade/downgrade.
