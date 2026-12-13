# Hostinger VPS launch readiness — do not launch yet

This document describes the current audit and remaining work. It is not an approval to put the app on the public internet. Do not use real customer data or accept payments until every blocker is resolved and independently verified in an isolated staging environment.

## Critical blockers

1. **Commerce API authorization is incomplete.** In the local running build, anonymous GET requests to `/api/v1/customers/`, `/api/v1/orders/`, `/api/v1/payments/`, `/api/v1/addresses/` and `/api/v1/inventory/stock/` returned HTTP 200. `REST_FRAMEWORK.DEFAULT_PERMISSION_CLASSES` is `AllowAny`; several viewsets do not override it. Verify and fix authorization on every list, detail, write and custom action. Public catalogue and guest checkout must be explicitly designed, not accidentally public. A signed-in customer must only access their own resources; admins need role checks on every management endpoint. Audit IDOR, ownership and guest token entropy/expiry. Test anonymous, customer A, customer B and admin roles against every endpoint and method. Client-side hiding is not security.
2. **Customer identity fallback is unsafe.** `common.identity.resolve_customer` can accept a client-provided customer ID when no authenticated customer is present. Replace that with authenticated ownership, preserving guest checkout through a separate unguessable, scoped guest credential. Do not just block it globally without testing the cart, customer login and checkout.
3. **Payment proof privacy.** Current payment files under `media/payments/proofs/` and `media/payments/verification/` may be directly accessible with a URL. Existing `deployment/nginx/ums_mart.conf` serves all `/media/` publicly. Payment proofs require protected storage and authenticated, authorized delivery, including ownership rules and non-cacheable responses. Test direct anonymous access and cross-customer access. Simply blocking those paths would also break the admin proof viewer.
4. **Production deployment configuration is incomplete for a single domain.** The existing Nginx configuration serves an API-only subdomain and should not be used as-is for the customer SPA and admin SPA. Design and test one-domain routing, TLS, media separation, cache rules and SPA fallbacks. Do not expose Gunicorn or PostgreSQL publicly.
5. **Secrets and integrations.** `backend.env` is tracked in Git; inspect its history for credentials and rotate any that were real or shared. Never commit production credentials. Review hardcoded provider defaults, configure dedicated production secrets and verify SMS/OTP, email/MFA, UPI and order flows with providers. Do not assume a QR image proves payment; verify the existing manual payment workflow with the operator.
6. **Media recovery and backups.** `backend/media/` is Git-ignored. Restore the actual product images or upload them through admin, and back up both database and media. Test a full restore to a separate environment, with restricted and preferably encrypted off-server backups. Database backups alone do not contain uploads.

## Single-domain routing target (design, not deployment instructions)

- `https://YOUR_DOMAIN/` — customer SPA with history fallback.
- `https://YOUR_DOMAIN/console/` — admin SPA, with its own history fallback and Vite asset base `/console/`.
- `/api/`, `/health/`, `/admin/` — Django upstream; `/static/` for collected Django assets.
- `/media/` — only explicitly public, validated files; private proofs must never be exposed here.
- Nginx terminates HTTPS and forwards the verified scheme; Gunicorn listens only on a private Unix socket. Configure valid `ALLOWED_HOSTS`, CSRF trusted origins and secure cookies.

The admin source supports `VITE_ADMIN_BASE_PATH=/console/ npm run build`; the router uses Vite's base. This only prepares the admin build. It does **not** install or secure the web server, API, database or uploaded files.

## Before a public launch

- Complete an endpoint-by-endpoint authorization review and adversarial automated tests; independently verify the fixes.
- Verify session isolation, CSRF, origin handling, rate limiting, OTP/MFA, password reset, expired and revoked sessions, guest cart ownership, refunds and staff operations.
- Make schema/docs private or disabled if not intended for public use; restrict logs and avoid sensitive values.
- Set strong unique environment-specific secrets, `DEBUG=False`, production settings, secure cookies, HTTPS and a trusted proxy configuration. Start HSTS cautiously and include subdomains only after confirming they all support HTTPS.
- Configure a dedicated non-root service account, firewall SSH/HTTP/HTTPS, automatic security updates, service monitoring, secure media handling and documented recovery.
- Run backend tests, dependency audits, Django `check --deploy`, migration checks, both frontend production builds and browser E2E tests on mobile/desktop. Verify deep links and SPA refreshes on the actual VPS.
- Run real but controlled tests of sign-in, checkout, inventory, payment confirmation, refunds, admin operations and backups on staging; obtain sign-off before enabling real traffic.
- Review legal/privacy, return, delivery and support information; remove any demo-only messaging only when the store can actually fulfil orders.

The existing `deployment/scripts/deploy.sh` and API-only Nginx config have not been verified for this one-domain architecture and are not safe to use unchanged. A successful build or `check --deploy` does not prove application authorization is secure.
