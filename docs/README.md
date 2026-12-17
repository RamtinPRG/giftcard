# Domain design

Design baseline for Assignment 3, Question 6, with implementation notes and verification guidance.

- [Ubiquitous language](ubiquitous-language.md): domain terminology and ownership.
- [Business rules](business-rules.md): numbered rules and concrete policies.
- [Bounded contexts](bounded-contexts.md): strategic boundaries, integration and persistence.
- [Aggregates](aggregates.md): tactical boundaries and state transitions.
- [Use cases](use-cases.md): workflows, contracts and acceptance criteria.

The assignment requests authentication, catalog, cart/payment, loyalty discounts, state transitions for orders/payments/card issuance/points, explicit context and aggregate boundaries, integration contracts, and meaningful tests with replaceable external services. The design was established before implementation; the context-specific notes below explain the implementation. The numerical rules, context decomposition and reliability mechanism are proposed design choices rather than course-mandated rules.

Run `make diagrams` at the repository root to generate PDFs with PlantUML. The two C4 files use the bundled C4-PlantUML standard library (`<C4/C4_Context>` and `<C4/C4_Container>`). The payment/email providers are in-process mock adapters in the implemented deployment, not externally deployed services. Other diagrams use ordinary PlantUML. Do not treat generated PDFs as source of truth.

## Implementation notes

- [Identity](identity.md), [Catalog](catalog.md), [Ordering](ordering.md),
  [Payment](payment.md), [Cards](cards.md), [Loyalty](loyalty.md): context-specific decisions.
- [Context integration](integration.md): final checkout coordinator, dispatcher and recovery;
  supersedes pre-integration limitations in the earlier notes.
- [Frontend](frontend.md): screens, API contracts and browser behavior.
- [Verification](verification.md): requirement-to-code/test traceability, local checks and demo.
