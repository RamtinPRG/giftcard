# Catalog context

Catalog is a supporting subdomain with a simple persistence-facing model and
transactional services. `catalog_products` is owned by Catalog alone. Other
contexts consume immutable `PriceQuote` values through `PriceQuoteReader`.
No cross-context ORM relationships are used.

## Policies

- Product IDs are UUIDs; price and denomination are separate positive integer
  EUR-cent values. Each is capped at 1,000,000,000 cents as a storage/input bound.
- Names are trimmed, nonempty, and at most 120 characters. Names need not be unique.
- Version starts at 1. Changing price, denomination, availability, or name
  increments it once. A no-op keeps the version. An edit with an outdated
  expected version fails even if the submitted values happen to match.
- Products are deactivated, not deleted. Public reads hide inactive products.
  Admin reads and the internal quote contract include them.
- An atomic UPDATE conditioned on the expected version prevents lost updates.
  No prior SELECT is required in the write transaction.
- `get_price_quotes(ids)` reads all requested offers in a single query and
  returns independent immutable values; missing products fail the request.
  Ordering will reject inactive quotes, compare accepted versions, and store
  accepted prices in its own immutable snapshots (C1/C2). Checkout is not
  implemented in this step.

## HTTP API

| Method | Path | Access |
| --- | --- | --- |
| GET | `/products` | Public, active only |
| GET | `/products/{product_id}` | Public, active only |
| GET | `/admin/products` | Administrator, all products |
| POST | `/admin/products` | Administrator |
| PUT | `/admin/products/{product_id}` | Administrator |

Create example: `{"name":"Demo card","price_cents":4900,"denomination_cents":5000,"active":true}`.
Update uses the same fields, including `active`, plus `expected_version` from
the last read. A stale version returns 409. Invalid input returns 422;
missing or publicly invisible products return 404. Responses include
`product_id`, `name`, `price_cents`, `denomination_cents`, `active`, `version`,
and `currency`. Use the administrator CLI from Identity to create an admin.

Run `make migrate` to apply revision `0002_catalog` before using the endpoints.
No sample products are inserted automatically. The integration tests exercise
HTTP access, validation, versioning, quote snapshots, concurrent writes and
migration reversibility.
