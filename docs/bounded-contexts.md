# Bounded contexts and architecture

The implemented system is a modular monolith: six logical bounded contexts in a single FastAPI application, one SQLite database and a separate React/Vite frontend. No Docker or external broker. The contexts are model boundaries, not independent processes. Classification assumes purchasing and issuing gift cards differentiate the business.

| Context | Subdomain | Owns | Tactical approach |
| --- | --- | --- | --- |
| Identity | Generic | Accounts, password hashes, roles | Transaction Script with authentication adapter |
| Catalog | Supporting | Product offers, versions, availability | Simple persistence-facing model with transactional services |
| Ordering | Core | Carts, checkout coordination, orders | Domain Model + Ports & Adapters |
| Payment | Generic | Payment attempts, refund state | Domain Model for lifecycle + gateway port |
| Cards | Core | Issued cards and delivery state | Domain Model + delivery port |
| Loyalty | Supporting | Balances, reservations, point ledger | Domain Model for balance invariants |

Each module owns its tables (prefixes `identity_`, `catalog_`, `ordering_`, `payment_`, `cards_`, `loyalty_`). Only the owning context writes them. Cross-context references use IDs and public contracts, not cross-context ORM relationships. Within complex contexts, pure domain code is independent of FastAPI and SQLAlchemy; application services orchestrate repositories and ports; infrastructure implements persistence; presentation exposes HTTP endpoints. Simpler contexts need not imitate every layer.

## Context Map

The arrows in `diagrams/context-map.puml` run from upstream supplier to downstream consumer. Since this is one team, OHS/PL are proposed public module interfaces and stable integration contracts, not a claim about actual team power dynamics. The consumer may translate external DTOs via an ACL where its model differs.

| Upstream | Downstream | Contract / relationship |
| --- | --- | --- |
| Identity | Catalog, Ordering, Payment, Loyalty, Cards | OHS/PL: authenticated principal (user ID, role); no credential model |
| Catalog | Ordering | OHS/PL: PriceQuote; Ordering ACL translates quote to order snapshot |
| Loyalty | Ordering | OHS/PL: reserve/release points and return discount; no balance entity |
| Ordering | Payment | OHS/PL: PaymentRequest; PL: OrderPlaced |
| Payment | Ordering | PL: PaymentSucceeded / PaymentFailed; Ordering decides acceptance and requests compensation for late success |
| Ordering | Cards, Loyalty | PL: OrderPaid; Loyalty also consumes OrderCancelled |
| Cards | Ordering | PL: GiftCardDelivered |

Dependencies in both directions are intentional protocol interactions; they do not justify importing each other's persistence or domain models. A central application-level coordinator wires the contracts to handlers. The dispatcher calls the internal Payment refund operation when Ordering reports that a successful charge needs compensation. OrderCancelled is consumed by Loyalty; Payment independently reconciles pending attempts, including those whose orders expired. Simulated external payment and email providers are accessed through ports. They are not additional internal bounded contexts.

## Persistence and reliability

- Configure SQLite foreign keys on every connection, WAL for the file database, and a bounded busy timeout. Use explicit transactions and conditional version updates or short serialized write transactions for concurrent aggregate mutations. Do not rely on row-level locks unsupported by SQLite.
- Persist each aggregate change and its outgoing integration events in the same local transaction (transactional outbox). Commit before invoking another context or external provider. A worker/dispatcher retries pending events; it must not mark delivery successful before durable handling. Store event IDs or business idempotency keys alongside consumer state. At-least-once delivery is acceptable; effects must be idempotent.
- Never hold a SQLite write transaction across external calls. External actions require durable intent plus stable provider idempotency keys. Mock providers should support repeat calls and querying an attempt's outcome. In-memory test fakes are allowed; a restart-safe demo provider or durable simulated outcomes are needed for crash-recovery demonstrations.
- Resolve the SQLite file path from backend configuration consistently with Alembic. Use temporary files for integration tests involving multiple connections. Store monetary amounts as integer cents and timestamps as UTC.
- No Event Sourcing or separate CQRS stores are required. Read endpoints may use read DTOs without introducing event-sourced persistence.
