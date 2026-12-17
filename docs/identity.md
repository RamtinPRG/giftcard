# Identity Context (Step 4)

Implements I1 using transaction scripts. The public cross-context contract is
`giftcard.identity.contracts.Principal(user_id, role)`. Consumers must use the
authenticated principal, not a user ID supplied by the browser. Resource-level
ownership checks belong in the resource's context; the ordering, card and
loyalty APIs are not implemented yet.

## Run locally

From the repository root, run `make migrate` before `make backend`. Public
registration always creates a customer, never an administrator. To create an
administrator, a trusted local operator with database access runs:

```sh
cd backend
uv run --locked python -m giftcard.identity.admin admin@example.com
```

The CLI prompts for the password without putting it into shell history. It
creates a new account only; it does not silently promote an existing user.
There are no built-in accounts or default passwords.

## HTTP contract

| Method | Path | Input | Success |
| --- | --- | --- | --- |
| POST | `/auth/register` | JSON email, password | 201: user_id, role |
| POST | `/auth/login` | JSON email, password | 200: access_token, token_type, expires_in |
| GET | `/auth/me` | Authorization: Bearer token | 200: user_id, role |
| POST | `/auth/logout` | Authorization: Bearer token | 204 |

Duplicate registration returns 409. Invalid registration input returns 422;
invalid credentials, missing/expired/revoked tokens return 401. A customer
accessing an administrator-only route receives 403. Future routes may use
`AuthenticatedPrincipal` or `AdminPrincipal` from `identity.routes` as FastAPI
dependencies. The Vite proxy adds `/api` on the frontend only.

## Security decisions and scope

- Addresses are syntax-validated using Pydantic EmailStr, trimmed, and casefolded
  (including the local part) as an explicit application policy. Email ownership
  verification is outside the demo scope. Uniqueness is enforced by SQLite.
- Passwords are 12–256 characters, hashed with scrypt and a random 128-bit salt.
  The format identifier `scrypt` denotes the fixed parameters N=32768, r=8,
  p=3; changing parameters in the future requires a versioned format and
  migration/rehashing plan. No plaintext passwords are stored.
- Instead of JWT, this modular monolith uses opaque 256-bit random bearer
  tokens, stores only SHA-256 digests, and checks session expiry and the current
  user role in the database on each request. Sessions expire after one hour
  (UTC epoch seconds); logout revokes only the supplied session. Expired
  sessions are cleaned up on successful login. Tokens survive app restarts.
- Registration and token persistence use independent short transactions;
  expensive password hashing happens outside SQLite write transactions.
- The first Alembic migration creates `identity_users` and `identity_sessions`.
  No table is created implicitly at server startup.
- This is a local course demo, not a production authentication service. Before
  public deployment, add HTTPS, rate limits, email verification, password reset,
  secure browser token handling, operational monitoring and other hardening.
  Do not use real account passwords for the demo or log bearer tokens.
