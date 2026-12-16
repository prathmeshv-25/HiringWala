# HiringWala — Authentication & Security Architecture

## 1. Security Overview

HiringWala combines cryptographic JWT authentication (`PyJWT`), OWASP-standard password hashing (`Argon2id`), distributed Redis controls, strict multi-tenant authorization, and hardened file/audit safeguards:

| Control | Implementation (`backend/app/core/` & `services/`) |
|---|---|
| **Access & Refresh JWTs** | `PyJWT` (`HS256`) with unique `jti`, `type` (`access` / `refresh`), `exp`, `sub`, `role`, `org_id` |
| **Refresh Token Rotation** | `POST /api/auth/refresh` revokes the presented refresh token immediately and issues a fresh access/refresh pair |
| **Password Hashing** | `Argon2id` via `argon2-cffi` (`time_cost=3`, `memory_cost=65536`, `parallelism=4`) + automatic upgrade of legacy PBKDF2/SHA-256 hashes |
| **Token Revocation** | Distributed Redis blacklist (`auth:revoked:{identifier}`) + fast local memory cache; `AUTH_STRICT_REVOCATION=true` fails closed (`503`) in strict/production mode |
| **Single-Use Tickets** | `TicketService` (`tickets.py`): atomic Lua `GET`+`DEL` consumption in Redis for WebSockets (`wst_*`) and resume downloads (`rdt_*`) |
| **Rate Limiting & Proxy Trust** | Sliding-window `RateLimiter` (`rate_limit.py`) using `get_client_ip(request)` with strict `TRUSTED_PROXIES` validation |
| **Demo Login** | Completely removed (zero unauthenticated demo tokens or auth-triggered seeding) |

---

## 2. JWT Structure & Distributed Revocation (`security.py`)

### Token Claims
- **Access Token** (`ACCESS_TOKEN_EXPIRE_MINUTES = 60`): `{"jti", "sub", "role", "email", "org_id", "type": "access", "iat", "exp"}`.
- **Refresh Token** (`REFRESH_TOKEN_EXPIRE_DAYS = 7`): `{"jti", "sub", "role", "email", "org_id", "type": "refresh", "iat", "exp"}`.
- **Key Guard**: Startup configuration rejects default/weak `SECRET_KEY` placeholders when `APP_ENV=production`.

### Privacy-Preserving Revocation (`get_token_identifier`)
Raw JWTs are never stored in Redis. Revocation derives a privacy-preserving key from the `jti` claim (`jti:<uuid>`) or SHA-256 digest of the signature (`sig:<sha256>`) with TTL matching the token's remaining lifetime.

---

## 3. Password Hashing (`hash_password`, `verify_password`)

- **New Hashes**: `Argon2id` (`PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)`).
- **Backward Compatibility**: Verifies existing `pbkdf2:sha256:*` (with `secrets.compare_digest`) and legacy hashes, automatically re-hashing to `Argon2id` upon login inside the login transaction.
- **Invitations & Team Onboarding**: Recruiter invitations use cryptographically random expiring tokens accepted via `POST /api/invitations/{token}/accept`; shared hardcoded team passwords have been eliminated.

---

## 4. Role-Based Access Control (RBAC) & Multi-Tenant Isolation

### Platform Roles (`PlatformRole`)
- `candidate` — Own profile, resumes, applications, interviews, offers, GDPR controls.
- `recruiter` / `hr` — Organization-scoped recruitment operations.
- `admin` — Global platform administration.

### Organization Roles (`OrgRole` in `organization_memberships.role`)
- `owner` — Full organization, branding (`manage_organization_branding`), settings, member management, jobs, rankings, interviews, offers, deletion.
- `admin` — Branding (`manage_organization_branding`), member, settings, job management/deletion, rankings, interviews, offers.
- `recruiter` — Job management, offers, interview evaluations, candidate & ranking visibility (read-only on org branding/settings).
- `hiring_manager` — View jobs/candidates/rankings and evaluate interviews.

Every recruiter query scopes by verified `OrganizationMembership` (`job.organization_id == membership.organization_id`). `get_current_recruiter_membership()` resolves context deterministically: (1) explicit `X-Organization-Id` header or `organization_id` query param (`400` if malformed), (2) validated JWT `org_id` claim, or (3) auto-resolution **only** when the user holds a single membership — multi-organization users without explicit or token context fail closed (`HTTP 400`). Over WebSockets, `_resolve_user_org_scopes()` freezes authorized organization IDs at connect time and `ConnectionManager` rejects unauthorized dynamic subscription frames (`FORBIDDEN_SUBSCRIPTION`) while filtering organization broadcasts per socket.

---

## 5. Trusted Proxies, Headers & CSP (`config.py`, `main.py`, `nginx.conf`)

- **Trusted Proxy Boundary (`TRUSTED_PROXIES`)**:
  - `get_client_ip(request)` inspects `X-Real-IP` / `X-Forwarded-For` **only** when the direct TCP socket peer IP belongs to `TRUSTED_PROXIES`.
  - In `APP_ENV=production`, `Settings.validate_trusted_proxies` rejects `'testclient'` and any CIDR broader than `/24`. `docker-compose.prod.yml` pins Nginx statically to `<NGINX_PROXY_IP>` on `proxy_net`.
- **Nginx & FastAPI Headers**:
  - `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`.
  - Conditional `Strict-Transport-Security: max-age=31536000` only on verified HTTPS requests (`SEC-F02`).
  - Hardened CSP in `nginx.conf` (`script-src 'self'` with zero `'unsafe-eval'` / `'unsafe-inline'`, explicit Sentry `connect-src`, `object-src 'none'`, `frame-ancestors 'none'`).

---

## 6. File Storage Security & Audit Redaction

- **Resumes**: Extension check + magic-byte signature validation (`%PDF-` / `PK\x03\x04`) + filename sanitization + SHA-256 checksum + private storage outside web root (`APP_ENV=production` fails closed `HTTP 503` if Supabase is unreachable). Downloads authorize via Bearer JWT or single-use `rdt_*` ticket (never URL JWTs).
- **Avatars & Organization Logos**: Validated via binary image inspection (`JPEG`/`PNG`/`WebP` `<= 5 MB`, Pillow EXIF stripping, SVG/GIF rejection); candidate avatars remain private behind tenant/owner auth while organization logos stream via public `ETag`-cached `/api/organizations/{org_id}/logo`.
- **Audit Logging (`audit_service.py`)**:
  - Non-committing (`db.add` + `db.flush`) so failed transactions leave zero phantom audit rows.
  - Recursive `_scrub_audit_value()` redacts keys (`password`, `password_hash`, `token`, `access_token`, `refresh_token`, `invite_token`, `invitation_token`, `secret`, `secret_key`, `authorization`, `api_key`, `ticket`) to `"[REDACTED]"`.
  - Uses `get_client_ip(request)` (`[:100]`) and length-bounded `user_agent` (`[:500]`).
  - Failed `404` resume download lookups do not record `"resume_downloaded"`.
