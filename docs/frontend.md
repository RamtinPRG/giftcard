# Frontend

React, TypeScript, Vite, Tailwind CSS and TanStack Query implement the optional browser UI. React Router handles page navigation. The Vite development proxy forwards `/api/*` to FastAPI on port 8000, stripping the `/api` prefix. There is no separate backend implementation and no new npm dependency.

## Run locally

From the repository root, initialize the database (`make migrate`), start `make backend`, then run `make frontend` in another terminal. Open http://localhost:5173. Create an administrator with `cd backend && uv run --locked python -m giftcard.identity.admin admin@example.com`. Sign in as this administrator to create products. Sign out and register a customer to purchase them. All payment and delivery operations are simulated.

## Screens and contracts

| Route | Access | API |
| --- | --- | --- |
| `/` | Public | `GET /products`, customer `GET/PUT /cart` |
| `/login`, `/register` | Anonymous | `POST /auth/login`, `POST /auth/register`, `GET /auth/me` |
| `/cart` | Customer | `GET/PUT /cart`, `GET /products`, `GET /loyalty`, `POST /orders/checkout` |
| `/orders`, `/orders/:orderId` | Customer | `GET /orders`, `GET /orders/{id}`, `POST /orders/{id}/payment`, `POST /orders/{id}/cancel`, `GET /payments/{id}` |
| `/cards` | Customer | `GET /cards` |
| `/loyalty` | Customer | `GET /loyalty`, `GET /loyalty/history` |
| `/admin` | Admin | `GET/POST /admin/products`, `PUT /admin/products/{id}` |

## Consistency and security

- The backend is authoritative for authorization, all totals and all lifecycle transitions. Client guards and input constraints are usability aids only.
- The client sends the accepted product version and expected cart revision. Changed offers require explicit acceptance and a saved cart before checkout. Unavailable offers must be removed. Admin updates use the version captured when editing begins.
- Checkout keys are stored in tab-scoped sessionStorage by customer, cart revision and points; identical retries reuse the key. If a response is lost after the cart changes, the Orders page can recover the placed order. Reload the cart and offers after a definitive conflict; an aborted checkout advances the cart revision on the backend.
- A bearer token is stored in sessionStorage for reloads. A 401 clears that session; logout revokes it on the backend. A fresh query cache is created on every token change. Passwords and gift-card codes are not stored in browser storage. The UI displays only codes returned by the authorized API. This is a local demo, not a production authentication deployment; sessionStorage is accessible to scripts, and production would need additional XSS, TLS and token-management hardening.
- Order, payment, card and loyalty pages poll their respective API endpoints while mounted; they do not assume immediate fulfillment after successful payment. Status, expiry and refund state come from the backend. No real card details are requested.

## Verification

`make check` runs both test suites, linters, backend format/type checks and the frontend build. The Vitest suite mocks HTTP and exercises login/logout, expired sessions, cart revisions, stale-price review, idempotent retry, payment and administrator conflicts. It does not replace the real-backend integration tests from Step 10.
