# Security and privacy

## Request and query boundaries

The browser submits JSON. Parsed language results, chips and direct API calls all pass through the same Pydantic models and semantic validator. Only named catalog columns and supported operators enter the compiler. User values become bound parameters. A screen cannot specify a relation, an SQL fragment or a freeform expression. Controls cap request size, prompt length, result size and query complexity.

PostgreSQL uses separate owner, application, ETL and screening roles. The screening role can read `metrics_snapshot` and `financials_annual`. Its default transaction is read-only with a two-second statement timeout. The API gets application and screening credentials. Only the worker gets the ETL credential. PostgreSQL and Redis use the private Compose network. [Roles](../infra/postgres/01-roles.sh) · [Grants and schema](../infra/postgres/02-schema.sql)

## Accounts and data ownership

Passwords use Argon2id. Browser sessions use a random token stored as a digest and an HttpOnly, SameSite=Lax cookie. The production override enables Secure. Sessions expire after seven idle days or thirty days in total. State-changing session requests require the per-session CSRF value. Personal tokens are shown once, stored as digests, revocable, and checked for read or read/write scope. A demo session gets its own randomly identified workspace.

Saved screens, conversations, alerts, tokens and notifications are scoped to their owner. A foreign object returns a generic missing-resource response. Creating a saved screen or alert supports idempotency keys. Updating a conversation checks its version. Account deletion removes the user’s own data. Parser logs record hashes and usage. The user’s actual conversation is retained in their workspace until deletion. Provider parsing sends the necessary sanitized message and screening context to the configured provider.

## Web and delivery

The gateway serves same-origin assets and blocks the private metrics route. React escapes user text. The API returns request IDs and problem details, with rate limits for login, catalog, language and screening requests. The gateway and application both enforce the request-size limit. The production Caddy configuration obtains TLS certificates for the configured host.

Alert creation and notification insertion use database uniqueness constraints. SMTP delivery uses a renewable-by-retry claim with a five-minute expiry, a stable message ID and bounded retries. A worker that fails after an SMTP server accepted mail and before its database commit can cause redelivery. SMTP recipients can use signed per-alert unsubscribe links. No unsubscribe secret or SMTP credential is included in the repository.

Use `make scan` for Gitleaks and `make check` for the offline suite. The CI definition includes source, dependency and passive web scans. The local service observations include PostgreSQL privilege failures, a Redis-compatible readiness probe, actual captured email, a 429 response after crossing quota, and browser rendering of user-provided text. Current verification and outstanding external gates are in [P5](progress/P5.md) and [P7](progress/P7.md).
