# CarryCart local development handoff — v1.0

## Delivered

- Working Python/SQLite web backend and responsive vanilla JavaScript storefront
- Separate customer, driver, and owner access; secure CLI owner bootstrap
- Public listings and stock, baskets, pickup or delivery checkout and server-validated JMD pricing/tax
- Owner-controlled pricing, approval, driver assignments, GPS setting, proof-of-delivery and storefront design
- Optional Shop for Me limited to CarryCart listings; delivery-only, owner-approved budgets, funding choices, shopping receipts and out-of-stock decisions
- Company driver accounts; job accept/decline or direct assignment, status and photo/PIN confirmation
- Customer order history, status changes, cancellation requests, and foreground location updates when enabled
- Separate fictional demo SQLite database; demo logins disabled in production
- PWA manifest/service-worker shell for HTTPS-hosted website
- Source-only Android Studio wrapper that will load the actual website when deployed

## Verification

- `python -m unittest discover -s tests -v`: **11 tests passed**.
- `node --check static/app.js`: JavaScript syntax valid.
- Headless browser smoke checks: demo customer login, products, basket, marketplace pickup, Shop for Me order, demo owner login, order and product management screens; **no JavaScript page errors**. Browser test used an in-process WSGI bridge because direct browser navigation is restricted in this environment.

## Not delivered yet

- Production HTTPS deployment and permanent shared web URL
- Compiled/signed Android APK and downloadable APK link
- Automatic email/push notifications, password recovery email, Android background GPS
- Live road-routing/geocoding integration and production hardening / security audit
- Production e-commerce settlement or payments (all payments are recorded as in-person)

No production credentials, database, customer information or Android signing key is included in the source ZIP.

## Hosting/Android release preparation (v1.1)
- Added Docker-based production hosting configuration and configurable persistent data directory.
- Added private, signed-APK GitHub Actions build workflow and explicit deployment runbook.
- No hosted domain, signed APK, release keystore, or public download URL has been created.
