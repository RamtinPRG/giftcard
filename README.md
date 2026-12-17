# GiftCard

A digital gift card marketplace designed using
Domain-Driven Design.

## Architecture

The backend is organized as a modular monolith
with explicit bounded contexts.

- Identity
- Catalog
- Ordering
- Payment
- Gift Cards
- Loyalty

## Technology Stack

### Backend

- Python 3.14
- FastAPI
- SQLAlchemy
- SQLite
- Alembic
- uv
- pytest

### Frontend

- React
- TypeScript
- Vite
- Tailwind CSS
- Vitest

## Requirements

- Python 3.14
- uv
- Node.js
- npm
- Make

## Getting Started

Copy the environment configuration:

```sh
cp .env.example .env
```

Install the dependencies:

```sh
make install
```

Start the backend:

```sh
make backend
```

Start the frontend in a separate terminal:

```sh
make frontend
```

The frontend is available at http://localhost:5173.

API documentation is available at
http://localhost:8000/docs.

## Testing

```sh
make test
```

## Verification

```sh
make check
```

## Database

The application uses SQLite and does not require
a separate database server.

Database migrations will be managed using Alembic.

## Documentation

Domain design, business rules and architecture
diagrams are maintained in the `docs/` directory.

## External Services

Payment processing and gift card delivery use
simulated providers. No real money is processed.
