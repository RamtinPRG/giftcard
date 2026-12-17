# GiftCard

An educational digital gift card marketplace using Domain-Driven Design.
The application is a modular monolith, not six independently deployed
microservices. Identity, Catalog, Ordering, Payment, Cards and Loyalty own
separate models and tables; versioned contracts and an at-least-once outbox
worker connect them. All payments, codes and deliveries are simulated.

## Requirements

- System Python 3.14 (developed against 3.14.10), uv
- Node.js compatible with the locked Vite toolchain, npm
- GNU Make; PlantUML with PDF support for regenerating diagrams

SQLite runs in-process: no database server, Docker or message broker is needed.
The backend uses FastAPI, SQLAlchemy and Alembic; the frontend uses React,
TypeScript, Tailwind CSS, React Router and TanStack Query.

## First run

From the repository root:

```sh
cp .env.example .env  # only if you do not already have a local .env
make install
make migrate
```

The default database is `backend/giftcard.db`. Migrations must run before the
application starts. The app does not create its tables automatically.

Create a demo administrator interactively (no default password):

```sh
cd backend
uv run --locked python -m giftcard.identity.admin admin@example.com
cd ..
```

Use a new demo password of at least 12 characters. Never reuse a real account
password. Start the backend and frontend in separate terminals:

```sh
make backend
```

```sh
make frontend
```

Open <http://localhost:5173>. API documentation: <http://localhost:8000/docs>.
The Vite development proxy forwards `/api` requests to the backend. Run one
backend worker for the local demo. The normal entry point enables automatic
workflow recovery; payment and fulfillment may complete at different times.

Sign in as the administrator and create an active product (for example a face
value of 5,000 cents and a selling price of 4,900 cents). Sign out, register a
customer and purchase products. Use a simulated successful, failed or unknown
payment outcome. View order status, delivered cards and loyalty history. Earn
points on a successful purchase before attempting redemption.

See [the verification and demo guide](docs/verification.md) for specific test
scenarios and expected business outcomes.

## Verification

```sh
make check
make diagrams
cd backend
uv run --locked alembic current
uv run --locked alembic check
```

`make check` runs both test suites, linters, Python format/type checks and the
frontend build. The head migration is `0007_integration`. Test databases are
isolated temporary files. Do not commit local databases, secrets, dependency
folders, logs or build outputs.

## Documentation

Start with [docs/README.md](docs/README.md) for the domain vocabulary, business
rules, context map, aggregate boundaries, state transitions and implementation
notes. [Context integration](docs/integration.md) describes the final workflow.
PlantUML sources and generated PDFs live in `docs/diagrams/`.

## Scope

This is a local course demonstration, not a production payment system. No
real payment credentials, real gift card redemption or live email sending are
supported. TLS, rate limiting, production session hardening, scalable queue
processing, operational monitoring and manual exception resolution are out of
scope. Provider ports support substituting test fakes without real services.
