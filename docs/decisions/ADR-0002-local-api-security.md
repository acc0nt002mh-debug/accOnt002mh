# ADR-0002: Local API security

- **Status:** Implemented Phase 0 security baseline for a single-user local workstation; this is not user authentication.
- **Authority:** Owner decision D-1 / v0.3.1 D-041, Architecture V2 security amendments, and the implemented backend.
- **Scope:** Records the current API controls, their limits, and the local-machine trust assumption.

## Decision

Do not add accounts or authenticate the single local user. Protect the loopback API with a narrow local-request guard and browser request checks. These controls reduce cross-origin browser access and accidental exposure; they do not authenticate callers or isolate local processes.

## Implemented controls

The implementation is in `LocalRequestGuard`, `Settings`, and the application factory and launcher.

- **Loopback bind:** the backend accepts only loopback IP literals (`127.0.0.1` or `::1`). It binds the configured fixed port (default 8000), verifies the bound socket is loopback, and exits on bind failure instead of choosing another port.
- **Host allow-list:** requests must contain exactly one Host value matching `localhost`, `127.0.0.1`, or `[::1]` at the configured backend port. Rejected hosts receive 421 `HOST_NOT_ALLOWED`.
- **Origin checks:** non-GET requests must contain exactly one allowed Origin. Development defaults are `http://localhost:5173` and `http://127.0.0.1:5173`; production defaults to the configured backend origin. A present but disallowed Origin is rejected.
- **Fetch metadata:** on non-GET requests, a present `Sec-Fetch-Site` must be a single `same-origin` or `none` value. The implementation accepts a missing `Sec-Fetch-Site` when the required Origin check passes. For GET, a present Origin must be allowed and `Sec-Fetch-Site: cross-site` is rejected.
- **State-changing request header:** every method other than GET must contain exactly one `X-XADB-Client: web` header. Missing, duplicated, or different values are rejected with 403 `CSRF_HEADER_MISSING`. The frontend API client adds it to non-GET requests.
- **No ambient credentials:** there is no login, authentication, HTTP session, cookie, token, or API credential flow. The frontend sends fetch requests with `credentials: "omit"`. No `Set-Cookie`, security scheme, or 401 authentication response is part of the API contract.
- **No CORS:** the backend does not emit CORS response headers. Development uses the Vite `/api` proxy; this is not an allow-all CORS policy.
- **Safe reads:** GET endpoints are contractually side-effect-free. The currently implemented GET endpoints expose health and system information only.
- **Errors:** API errors use `application/problem+json` with the shared Problem schema. The OpenAPI snapshot references that schema for each documented Problem+JSON response.
- **API response headers:** the guard sets `X-API-Version: 1`, `X-Request-ID`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`, and `X-Frame-Options: DENY`. Interactive FastAPI docs are enabled only in `XADB_ENV=dev`.

Implementation links: [LocalRequestGuard](../../backend/app/core/security.py), [Settings](../../backend/app/config.py), [application factory and launcher](../../backend/app/main.py), [error responses](../../backend/app/core/errors.py), [system routes](../../backend/app/api/v1/system.py), and [frontend API client](../../frontend/src/api/client.ts).

## Threat model and residual risks

| Threat | Current mitigation | Residual risk |
|---|---|---|
| A hostile website attempts a browser request to localhost | Exact Host allow-list; Origin and Fetch Metadata checks; custom header on non-GET; no CORS; no ambient credentials; GET is read-only | Browser bugs, extensions with page access, or alternate local proxies can bypass assumptions |
| DNS rebinding or a hostile Host header | Exact loopback Host authority allow-list and loopback-only bind | Does not protect against a local process that can connect using an allowed Host |
| Accidental network exposure | Non-loopback bind is rejected and checked after bind | User-created tunnels, port forwarding, reverse proxies, or host compromise are outside the application's control |
| Another local process or OS user calls the API | Workspace files rely on OS permissions; request guard rejects ordinary hostile browser requests | The API itself is open to any local process. Non-browser clients can forge headers; multi-user-machine isolation is not provided |
| Compromised workstation or user account | No application-level mitigation is claimed | An attacker controlling the OS, account, browser profile, or local process can access local data and invoke the API |
| Sensitive data leaks in errors or caches | Generic unhandled-exception details; sanitized validation messages; `Cache-Control: no-store`; hardening headers | `DomainError.detail` is caller-supplied and passed through without automatic redaction; future routes must keep secrets, raw values, and absolute local paths out of those details |

### Problem response detail boundaries

- **Unhandled exceptions:** the generic exception handler returns a safe generic detail rather than the exception text or stack trace.
- **Request validation:** the overall detail and per-field messages are generic; error codes are normalized, and locations are limited to string/integer path tokens. Rejected input values are not echoed in field messages.
- **Domain errors:** `DomainError.detail` is passed into the Problem+JSON response unchanged. There is no automatic redaction. Future service and route implementations must not place secrets, raw values, or absolute local paths in a `DomainError.detail`.

The trusted environment is one user's local Windows workstation. Loopback binding limits network reachability but does not eliminate local-machine threats. This design is not suitable as a remotely accessible or multi-user service without a separately reviewed security architecture.

## Browser-origin considerations

The browser loads the frontend from Vite on port 5173 and sends relative `/api/v1` requests through Vite's proxy to the backend on `127.0.0.1:8000`. The backend applies the request guard to proxied requests. If Vite starts on a different port, its Origin will not match the default development allow-list; use the expected port or deliberately configure the local allow-list. Do not solve this by enabling permissive CORS.

The custom header is a browser cross-origin preflight trigger, not a secret. These controls are not an access token and must not be documented or treated as authentication.

## References

The decision is D-1 / D-041 in the v0.3.1 security baseline (`implementation_v0.3.1.md`, sections L.0–L.1) and is carried in section 8 of the Architecture V2 blueprint and AR-26 of the decision register. Runtime behavior is defined by the linked application files and the generated OpenAPI contract.
