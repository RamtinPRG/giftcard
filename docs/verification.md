# Requirement traceability and final verification

Assignment 3, Question 6 requires a working gift card marketplace with explicit
DDD boundaries, business rules and meaningful tests. This guide maps those
requirements to implementation artifacts. It does not assert that a particular
checkout or test run passed on an evaluator's machine.

Paths in the table are relative to `backend/src/giftcard/` and `backend/tests/`.

| Requirement / rule | Implementation evidence | Test evidence |
| --- | --- | --- |
| I1: auth, normalized email, roles, ownership | `identity/service.py`, `identity/routes.py`, context route guards | `integration/test_identity.py`, `integration/test_ordering.py`, `integration/test_cards.py`, `integration/test_loyalty.py` |
| C1–C2: active offers, versioned pricing | `catalog/service.py`, `catalog/contracts.py`, `ordering/application/service.py` | `integration/test_catalog.py`, `integration/test_ordering.py` |
| O1–O3: valid cart, fixed snapshot, idempotency | `ordering/domain/model.py`, `ordering/application/service.py`, `ordering/infrastructure/models.py` | `unit/test_ordering_domain.py`, `unit/test_ordering_recipient.py`, `integration/test_ordering.py`, `integration/test_workflow.py` |
| O4–O5: deadline, cancellation, fulfillment | `ordering/domain/model.py`, `ordering/application/service.py` | `unit/test_ordering_domain.py`, `integration/test_workflow.py` |
| P1–P3: payment lifecycle, timeout, compensation | `payment/domain/model.py`, `payment/application/service.py`, `payment/infrastructure/gateway.py` | `unit/test_payment_domain.py`, `integration/test_payment.py`, `integration/test_workflow.py` |
| G1–G3: unique issue, delivery and expiry | `cards/domain/model.py`, `cards/application/service.py` | `unit/test_cards_domain.py`, `integration/test_cards.py`, `integration/test_workflow.py` |
| L1–L5: points, discount, reservation and settlement | `loyalty/domain/model.py`, `loyalty/application/service.py` | `unit/test_loyalty_domain.py`, `integration/test_loyalty.py`, `integration/test_workflow.py` |
| Replaceable providers | `payment/application/ports.py`, `cards/application/ports.py` | Timeout/retry fakes in Payment, Cards and Workflow integration tests |
| Durable cross-context processing | `integration/outbox.py`, `integration/workflow.py`, checkout intents in Ordering | `integration/test_workflow.py` |
| Persistence and schema | `shared/infrastructure/database.py`, Alembic revisions 0001–0007 | `integration/test_database.py`, `integration/test_migrations.py`, migration round-trip tests |

Strategic design: [vocabulary](ubiquitous-language.md), [context boundaries](bounded-contexts.md), [context map](diagrams/context-map.puml).
Tactical design: [aggregates and states](aggregates.md), [rules](business-rules.md).
Contracts and use cases: [use cases](use-cases.md), [workflow](integration.md).
The optional browser UI has its own Vitest suite in `frontend/src/App.test.tsx`.

## Local final checks

From the project root, run `make install`, `make migrate`, `make check`, and
`make diagrams`. Then from `backend/` run `uv run --locked alembic current`
(expect `0007_integration (head)`) and `uv run --locked alembic check`.
Record actual results, runtime versions, commit hash and any limitations in
the report. Do not substitute predicted counts for observed results.

## Demo walkthrough

Use a fresh local demo database (or new customer and new products). Start the
backend and frontend as described in the root README. All prices below are EUR.

| Scenario | Action | Expected result |
| --- | --- | --- |
| Customer purchase | Admin creates active card priced at 100.00; customer buys quantity 2, no points; simulate success | Eventually fulfilled; 2 distinct delivered cards; balance 200 |
| Loyalty redemption | Same customer buys quantity 2 again and redeems 100 points; simulate success | Subtotal 200.00; discount 1.00; payable 199.00; balance eventually 299 |
| Failed payment | New order redeems 100 points; simulate failure | Order cancelled; reservation released; no new cards or earnings; balance 299 |
| Unknown result | Start a new order; simulate unknown, then success | First status pending; same payment ID on retry; one charge |
| Price change | Place offer in cart; change price in admin session; attempt checkout without accepting it | Checkout blocked or returns conflict; accepting and saving the new quote enables checkout |
| Ownership | Use a second customer account to attempt to access a first customer's order/card URL | Not found or denied; no private data returned |

The late-payment refund, exact expiry boundaries, simulated delivery failure,
concurrent spending and crash-replay cases are best demonstrated with automated
tests using a controlled clock and replaceable providers rather than waiting
for the actual validity periods.

## Before submission

- Run the full local checks and record their real results.
- Regenerate and review diagrams, especially the updated context map.
- Verify the practical report describes the implemented system and the
  difference between planned design and any deviations.
- Review the Git diff and commit intended source, lockfiles, documentation and
  generated diagrams. Keep `.env`, databases, `node_modules`, `.venv`, and
  build output untracked/ignored.
- Use the course packaging script from the outer assignment repository. It
  reads only committed project files and requires a clean nested repository.
