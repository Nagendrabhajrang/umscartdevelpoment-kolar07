# Hostinger VPS: one-domain deployment (staging first)

This is a deployment preparation guide, **not confirmation of a safe launch**. Never put real customers or payments onto a public server until the security and operational checks at the end pass. These instructions require Ubuntu/Debian, an SSH key, an actual domain, VPS root/sudo access, a real mail/SMS provider, and a private PostgreSQL database. Substitute `YOUR_DOMAIN` and `YOUR_REPOSITORY_URL` before executing anything. Do not paste real secrets into chat or Git.

Production uses account login for checkout and order tracking. Guest browsing and guest carts are available; guest checkout and number-plus-phone order lookup are intentionally disabled. Orders are tracked after signing in. Older, non-UUID guest cart keys are discarded by the frontend when upgraded.

## 1. VPS prerequisites

- Point your domain A record to the VPS IPv4 (and AAAA only if IPv6 actually works).
- Install current security updates, Nginx, PostgreSQL, Certbot with the Nginx plugin, Python 3 with venv and development libraries, Git, Node.js and npm. Use a supported Node version compatible with this repository's Vite 5. Configure the firewall to permit SSH and ports 80/443; do not expose PostgreSQL or Gunicorn. Confirm SSH remains accessible before enabling a firewall.
- Create a non-root `umsmart` account, add it to `www-data`, and clone the repository at `/home/ums_mart`. The web server must be able to traverse that directory and read built assets. Keep `.env` mode 0600 and owned by `umsmart`, not web-readable.
- Set up a PostgreSQL role and database owned by that role with a unique password. Bind PostgreSQL to localhost and do not open its port to the internet.

## 2. Environment and build (VPS shell)

Use the exact checkout path expected by the supplied systemd service and template. As the application user:

```bash
cd /home/ums_mart
python3 -m venv venv
venv/bin/pip install -r backend/requirements.txt
cp deployment/production.env.example backend/.env
chmod 600 backend/.env
# Edit backend/.env privately: set a fresh Django key, database credentials,
# domain/origins, SMTP and real OTP provider settings. Never leave placeholders.
# Generate a Django secret with: venv/bin/python -c 'from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())'
mkdir -p backend/media backend/logs backend/staticfiles
cd backend
../venv/bin/python manage.py check --deploy
../venv/bin/python manage.py migrate --noinput
../venv/bin/python manage.py collectstatic --noinput
cd ../frontend/customer-web
npm ci
npm run build
cd ../admin-dashboard
npm ci
VITE_ADMIN_BASE_PATH=/console/ npm run build
```

Do not run `seed_data` against real data or overwrite existing uploads. Provision the initial admin with the project's `create_admin` command only after reading its `--help`; ensure real MFA delivery works. `check --deploy` warnings must be reviewed; a successful check is not an authorization audit.

The encrypted-URL feature is off by default. If it is enabled for staging, supply `ENCRYPTED_URL_ENABLED=True` and a private base64url-encoded 32-byte `ENCRYPTED_URL_KEY` through the protected environment; never paste the key into chat or Git. The single-domain Nginx template proxies `/_secure`, `/_pages`, `/__secure_assets` and the root `/sw.js` to Django so those requests cannot fall through to the static customer SPA fallback; the worker remains available in legacy mode. The example uses the default prefixes: if you override `ENCRYPTED_URL_PREFIX` or `ENCRYPTED_PAGE_PREFIX`, update the corresponding Nginx locations as well. Secure asset delivery deliberately does not expose JavaScript source maps.

## 3. Service, Nginx and TLS (VPS administrator)

- Install `deployment/scripts/ums-mart.service` after reviewing the user, paths and permissions. The service expects `/home/ums_mart/venv`, `backend/.env`, writable `backend/media` and `backend/logs`, and creates `/run/gunicorn/ums_mart.sock`. Test with `systemctl status ums-mart` and `journalctl -u ums-mart`. Never bind Gunicorn publicly.
- Copy `deployment/nginx/single_domain_proxy.inc` to `/etc/nginx/snippets/usm-proxy.conf`. Copy `deployment/nginx/single_domain.conf.example` into sites-available, replacing `YOUR_DOMAIN` with your actual DNS hostname. Enable the site and remove any conflicting default site. Run `sudo nginx -t` before reload.
- The example starts on HTTP solely to allow certificate provisioning. After DNS resolves, use Certbot's Nginx installer for the domain and verify it installs automatic HTTP-to-HTTPS redirection and certificate renewal. Do not accept real data until HTTPS and automatic renewal have been independently tested. Start with short HSTS and do not include subdomains until all subdomains support HTTPS.
- The example explicitly denies `/media/payments/` and permits only images in the specified public media directories. Apply equivalent denial to all other web servers, object stores and CDNs; old direct proof links must return 404. The authenticated `/api/v1/payments/secure-proofs/` endpoint serves proofs to staff.

## 4. Required staging sign-off

1. Test the complete store and admin in the actual HTTPS environment: browser refresh/deep links, `/console/` assets, separate admin/customer cookies, session expiry, OTP, MFA, password reset, CSRF and logout.
2. Test two real test accounts: customer A cannot access or modify B's orders, addresses or payment data; anonymous users cannot access management APIs. Confirm catalog/cart still work before login. Test staff permissions and forbidden actions, including negative and malformed requests.
3. Verify proof files: anonymous and customer requests to private proof URLs fail; admins can view allowed files; `/media/payments/` and any legacy proof URLs cannot be fetched. Verify Nginx and CDN cannot bypass these rules.
4. Run controlled end-to-end ordering, stock decrement, delivery charges, cancellation, manual UPI verification, refund and email/SMS delivery tests against test data. Confirm payment has actually settled before approval. Restore actual product images; they are not in Git.
5. Back up PostgreSQL **and** media to encrypted off-server storage; document retention and perform a restore to a separate environment. Install monitoring, security updates and certificate expiry alerts. Rotate any previously exposed credentials.
6. Audit dependencies, review all endpoints and permissions, carry out independent security testing and legal/privacy review, and get sign-off. Test with actual payment and messaging providers before enabling live traffic.

The old `deployment/scripts/deploy.sh` and API-only `deployment/nginx/ums_mart.conf` are not the deployment workflow for this single-domain example. Do not assume they provide atomic deployment or rollback.
