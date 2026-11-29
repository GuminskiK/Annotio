# Security review

**Review date:** 2026-11-28  
**Scope:** Static review of the Annotio frontend and backend. No production
environment, ignored `.env` values, or external systems were accessed.

## Findings

| # | Severity | File(s) | Lines | Finding |
|---|---|---|---|---|
| 1 | CRITICAL | `backend/src/app/core/config.py`, `backend/src/app/main.py` | `8-11`, `60-70` | Default administrator credentials can create an active superuser when the database is empty and deployment settings are omitted. |
| 2 | HIGH | `backend/src/app/modules/tasks/routers/task_assignments.py`, `backend/src/app/modules/tasks/models/TaskAssignments.py` | `61-67`; `35-40`, `55-61` | Assignment read endpoints lack authentication and ownership checks. Responses can expose worker results and assignment tokens. |
| 3 | HIGH | `backend/src/app/deps/users.py`, `backend/src/app/core/config.py`, `nginx/nginx.conf` | `53-60`; `18-20`; `20-22` | The authenticated-request path reissues the session cookie with `Secure=False`, overriding the configured cookie setting. If HTTP is reachable, the browser can send the cookie before the HTTPS redirect. |
| 4 | HIGH | `backend/src/app/modules/auth/services/email_service.py` | `21-28` | SMTP TLS and certificate validation are disabled, potentially exposing configured SMTP credentials and account recovery or activation links in transit. |
| 5 | MEDIUM | `backend/src/app/modules/auth/services/users_service.py`, `backend/src/app/deps/users.py` | `277-288`, `347-381`; `36-51`, `75-90` | Password reset and account removal do not revoke all Redis-backed sessions or API-key authentication caches. |
| 6 | MEDIUM | `backend/src/app/modules/campaigns/routers/campaigns.py`, `backend/src/app/modules/tasks/routers/tasks.py`, `backend/src/app/modules/tasks/services/task_crud.py` | `73-75`, `89-91`; `34-49`, `67-69`; `160-184` | Public campaign/task reads do not consistently restrict results to published or active campaigns, potentially exposing drafts, budgets, and task content. |

## Details and recommended remediation

### 1. Default administrator credentials

If administrator settings are omitted and the database is empty, startup can
create a superuser from weak fallback credentials. Require explicit,
high-entropy bootstrap configuration, avoid reusable defaults, and require
credential rotation and MFA before administrative access. Deployment
overrides were not verified.

### 2. Assignment authorization and response exposure

The assignment list and read routes accept caller-supplied identifiers without
requiring authentication or checking whether the caller is the worker, campaign
owner, authorized auditor, or administrator. The response model inherits
assignment fields that include `result_data_json` and exposes the token.
Require authentication, scope every query to the authorized principal, and use
separate response models that omit tokens and unrelated data.

### 3. Session cookie `Secure` attribute

The authenticated-request dependency sets `secure=False`, even though the
cookie configuration supports a secure setting. Use the same secure cookie
configuration for every response that sets or refreshes the session cookie.
For production, also configure HSTS and verify that HTTP is not an application
entry point.

### 4. SMTP transport security

SMTP is configured without TLS and without certificate verification. Require
verified TLS for remote SMTP and fail closed if secure transport is
unavailable. Plaintext delivery should be limited to an explicitly configured
local development mail service.

### 5. Session revocation after credential/account changes

Password reset changes the stored password without clearing all existing
sessions or API-key caches. Account removal also does not reliably clear those
caches. Revoke them after reset/removal and check account status during
authorization so stale cache entries cannot preserve access.

### 6. Public access to drafts

Public campaign and task reads do not consistently enforce publication or
active status. Enforce those conditions server-side; require authorization for
draft/private data, and do not rely on a client-supplied availability filter.

## Privacy and data lifecycle gaps

- `ResourceFile.retention_period` exists in
  `backend/src/app/modules/tasks/models/ResourceFile.py:10-14`, but no
  scheduled consumer or object deletion workflow was found. There is no
  configurable deletion of tasks and related files a configured number of days
  after campaign completion.
- No assignment anonymization workflow was found that preserves the
  financial/history data needed for balances and aggregates while removing
  worker identity.
- Account removal currently attempts immediate hard deletion. No configurable
  seven-day delay, anonymization workflow, or financial-history-preserving
  process was found.
- No file-access audit trail was found during this static review.

Implement retention and anonymization as explicit, configurable background
workflows. Define which data must be retained for financial/legal obligations,
delete stored objects as well as database references, and make the operations
retryable and auditable.

## Other reviewed controls

- **CSRF:** State-changing routes use cookie authentication. `SameSite=Lax`
  provides some cross-site mitigation, and the configured CORS origins are
  explicit rather than wildcarded. No confirmed CSRF exploit path was
  identified. Add Origin/Referer validation or CSRF tokens, particularly if
  untrusted sibling subdomains can exist.
- **XSS:** No direct unsafe HTML sink was found in the reviewed frontend.
  Task instructions are rendered as text by React, so general-purpose
  sanitization is not indicated for those locations. Continue to avoid unsafe
  HTML insertion and sanitize any future rich HTML content with an
  allowlist-based sanitizer.
- **CORS and headers:** The reviewed CORS configuration uses explicit origins.
  No CSP, HSTS, or related security-header configuration was found; configure
  production-appropriate headers and review whether the development server can
  be exposed publicly.

## Limitations

This was a static code review, not a penetration test. No attack payloads or
external systems were used. The ignored `.env` and deployment overrides were
not inspected, so deployed credentials, cookie settings, origins, and SMTP
configuration remain unverified. Findings should be validated against the
deployment configuration before release.

## Remediation follow-up

The following changes were implemented after the initial review:

| # | Status |
|---|---|
| 1 | Deferred per owner request: administrator bootstrap credentials remain configurable; deployment configuration still needs verification. |
| 2 | Fixed: assignment endpoints require authentication and ownership, campaign-owner, assigned-auditor, or admin authorization; read DTOs omit tokens and submitted results. |
| 3 | Fixed: refreshed cookies use configured `HttpOnly`, `Secure`, and `SameSite` settings; stale sessions are checked against the current database user. |
| 4 | Fixed: remote SMTP requires TLS with certificate validation; local Mailpit remains available without TLS. |
| 5 | Fixed: password reset and account deletion revoke sessions and API keys; API-key requests verify the current user and persisted key. |
| 6 | Fixed: campaign/task reads require authentication and non-admin listings expose only active campaigns or the caller's own campaigns. |
| Privacy | Implemented: due account anonymization after the configured delay, task/resource deletion after campaign completion plus configured retention, assignment-history preservation, access logging, and admin monitoring. |

`TASK_RETENTION_DAYS` defaults to 30, `ACCOUNT_ANONYMIZATION_DELAY_DAYS` to 7,
and `PRIVACY_WORKER_INTERVAL_SECONDS` to 3600. The privacy worker marks a
campaign finished after every task reaches its accepted-assignment requirement
and no assignment remains open. Finalized assignment records retain their
status/title and financial history while task results and access credentials are
removed. In-progress assignments remain linked until finalized.

Origin and Fetch Metadata checks now protect cookie-authenticated mutations,
and security headers are emitted for API responses and the proxied frontend.
The frontend is currently served by Vite's development server, so a strict
Content-Security-Policy is intentionally not set here; configure and validate
one when production static serving replaces Vite. Initial-admin defaults and
the actual ignored `.env` deployment values remain outside this change.
