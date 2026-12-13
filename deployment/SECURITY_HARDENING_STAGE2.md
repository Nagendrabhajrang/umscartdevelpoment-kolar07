# Commerce authorization hardening — staging only

This patch is a **partial security hardening**, not public-launch approval. It relies on `DJANGO_SETTINGS_MODULE=config.settings.production`. Development still permits the legacy header-based behavior; never expose development settings publicly.

## Changes
- Production blocks unauthenticated customer, order, address, payment, inventory, and administrative cart endpoints. Authenticated customer access to orders, addresses, and selected payment actions requires a linked customer profile, is limited to specified actions and checks object ownership. Administrative operations require the admin role.
- The legacy client-supplied customer-ID fallback is ignored in production. Guest cart endpoints still use their existing guest key.
- Production DRF defaults to deny, with a narrow allowlist of public storefront operations. Unclassified endpoints require an administrator. API schema documentation requires admin by default.
- Payment proof serializers use staff-only `/api/v1/payments/secure-proofs/.../` URLs. The special proof endpoint selects the admin session cookie for image/link requests, requires a verified admin session, applies `no-store` and serves non-image files as downloads. Install the matching web-server restriction: the example Nginx config denies `/media/payments/`. Applying a Git patch **does not change the live Nginx configuration**. Any other reverse proxy, CDN, storage or old Nginx configuration must deny every direct payment document URL, including legacy URLs. Test both old and new paths anonymously against the deployed system.

## Important temporary functional restrictions
- Guest checkout and guest order lookup are disabled under production settings. The existing guest checkout trusts a mobile number and can reuse or merge that customer's active cart; order lookup uses order number plus contact details. Do not re-enable without a secure guest ownership/verification design and abuse controls. Guest UPI proof submission is also unavailable. Signed-in checkout and customer actions require end-to-end staging verification.
- Staff proof access relies on the admin session cookie. It must be tested in the real same-domain setup; preview/bearer-only environments may not support images opening in a new tab.
- The Nginx example remains API-only and is not the complete single-domain Hostinger configuration. Do not use it as a complete launch recipe.

## Remaining release blockers
- Design secure guest checkout, order recovery, and guest payment authorization, including expiry, replay protection, cross-user isolation and throttling. Until then guest flows are deliberately unavailable in production.
- Independently audit and test every endpoint, action and serializer, including account, role changes, public store settings, anonymous routes, coupon and payment flows. Verify permission checks for cross-customer writes and any explicit view-level overrides. Fail-closed defaults do not prove full security.
- Configure and test HTTPS, proxy headers, rate limits, SMTP/SMS, UPI settlement, non-root services, firewall, secrets, logging, database/media backups and full restores on the actual VPS. Validate authentication, CSRF, login/MFA, order placement, stock, refund and media end to end with separate customer and admin sessions.
- Restore product media files; inspect/rotate any real secrets previously committed or distributed. Carry out dependency and penetration reviews.
- Never publish until the above passes on staging and has independent security sign-off.
