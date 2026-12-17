# Domain design

Proposed baseline for Assignment 3, Question 6. Review before implementation.

- [Ubiquitous language](ubiquitous-language.md): domain terminology and ownership.
- [Business rules](business-rules.md): numbered rules and concrete policies.
- [Bounded contexts](bounded-contexts.md): strategic boundaries, integration and persistence.
- [Aggregates](aggregates.md): tactical boundaries and state transitions.
- [Use cases](use-cases.md): workflows, contracts and planned acceptance tests.

The assignment requests authentication, catalog, cart/payment, loyalty discounts, state transitions for orders/payments/card issuance/points, explicit context and aggregate boundaries, integration contracts, and meaningful tests with replaceable external services. These documents cover the planned design; code and tests will be added in later increments. The numerical rules, context decomposition and reliability mechanism are proposed design choices rather than course-mandated rules.

Run `make diagrams` at the repository root to generate PDFs with PlantUML. The two C4 files use the bundled C4-PlantUML standard library (`<C4/C4_Context>` and `<C4/C4_Container>`). The payment/email providers are in-process mock adapters in the initial deployment, not externally deployed services. Other diagrams use ordinary PlantUML. Do not treat generated PDFs as source of truth.
