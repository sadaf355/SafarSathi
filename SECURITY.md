# Security Policy

## Reporting a vulnerability

Please report security issues privately through GitHub: open the repository's **Security** tab and choose **Report a vulnerability**. Include steps to reproduce, expected vs actual behaviour, and the potential impact. Please do not open a public issue for security problems.

## Security controls

- **Sessions**: a small stdlib-only HMAC-SHA256 signed token (`traveler_id:issued_at:signature`), verified with a constant-time comparison and rejected after `AUTH_TOKEN_TTL_DAYS`. There is no server-side revocation list, so expiry is the only way a token stops working early.
- **Passwords**: salted PBKDF2-HMAC-SHA256 (200,000 iterations), with length and complexity rules.
- **Startup guard**: the backend refuses to boot with the default `AUTH_SECRET` whenever `ENVIRONMENT` is not `development`.
- **Tenant isolation**: every trip, booking, disruption and notification is scoped to the authenticated traveler; other users' resources return `404`.
- **Input validation**: Pydantic schemas on every endpoint, bounded string lengths, chronological date checks.
- **Rate limiting**: per-IP limits (SlowAPI) on auth, disruption, recovery and assistant endpoints. The container runs uvicorn with `--proxy-headers` so limits apply per real client IP behind a proxy. Limits are in memory and per process.
- **CORS**: only the origins listed in `CORS_ORIGINS` are allowed. An optional `CORS_ORIGIN_REGEX` exists for preview URLs; it is unset by default.
- **AI boundary**: language models can propose changes but never apply them; applying a recovery always needs explicit user confirmation. Public social text is treated as untrusted and unsafe links are dropped.

## Known limitations

- The session token is stored in the browser's `localStorage`.
- The public demo traveler's credentials are intentionally public. Do not store anything sensitive in the demo account.
- Rate-limit and AI-budget counters are per process, so they assume a single backend instance.
