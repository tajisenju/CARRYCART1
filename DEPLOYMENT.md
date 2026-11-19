# RPF EATS public website and Android release guide

## Important release status
This project is packaged for deployment, **not yet hosted**. No live URL or signed APK is included. Do not accept real orders until the production readiness checks are complete.

## A. Deploy the *existing Python website* using a container-compatible host
Railway is an example; another Docker-capable Python host with durable storage works.

1. Store the clean project in a **private Git repository**. The project source must include `Dockerfile`, `railway.json`, `requirements.txt`, `app.py`, and `static/`.
2. In your hosting provider, create a service using that repo (Dockerfile build). Allocate a **persistent volume** mounted at `/data`. A temporary filesystem will destroy customer accounts, products, uploads and orders after a restart. Confirm the platform supports persistent volumes and review pricing before proceeding.
3. Add private environment variables using the provider's secrets interface:
   - `APP_ENV=production`
   - `DEMO_ENABLED=0`
   - `CARRYCART_DATA_DIR=/data`
   - `APP_SECRET` = a randomly generated, **stable**, private 32+ character value. Do not change it after launch without a controlled session-reset plan.
   - Optional `ROUTING_API_URL` = provider-approved OSRM-compatible HTTPS routing URL if using verified distance pricing; otherwise use flat delivery fees.
4. Deploy and confirm `/api/health` responds with `{"status":"ok"}` over HTTPS. Never share an unverified link.
5. Before publicly advertising the website, create the **private owner** in a secure remote shell using `python app.py create-owner`. Enter owner email, name, a strong password, and a separate owner code of at least 7 characters. The public site intentionally has **no owner signup**. Ask your hosting provider for a one-off remote command/shell if needed. Never paste owner password or code into this chat or the repository.
6. Confirm demo sign-in is absent, default database is persisted on the volume, customer sign-up and checkout work, uploads persist after restart, HTTPS session cookies are `Secure`/`HttpOnly`, and backend owner/driver permissions work.
7. Set up periodic **offsite backups** of `/data` (SQLite database and uploaded images). Back up SQLite safely using its backup API or a database-native backup command, not an unsafe copy during writes. Test a restore before launch.

**Cost note:** APK distribution can avoid Google Play fees, but hosting with persistent volumes, map services, bandwidth and other operational services may cost money. Do not assume a zero-cost production plan.

## B. Signed Android APK (direct download, outside Play Store)
`android-wrapper/` is Android Studio source for a **foreground-only WebView wrapper** of the HTTPS website. It is not an independent offline Android backend. Real background GPS and push notifications are not implemented yet.

1. Verify the public website and `/api/health` over HTTPS first.
2. Create a unique **Android release keystore** in Android Studio or with `keytool`. Back it up securely: losing it may prevent compatible app updates. Do not share the keystore or passwords in chat, in code, or publicly.
3. On a private GitHub repo, configure these **Actions secrets** in repository settings:
   - `CARRYCART_KEYSTORE_B64`: base64-encoded keystore contents
   - `CARRYCART_STORE_PASSWORD`
   - `CARRYCART_KEY_ALIAS`
   - `CARRYCART_KEY_PASSWORD`
4. On GitHub Actions select **Build signed RPF EATS Android APK** → Run workflow, and provide your verified HTTPS website URL.
5. Download the private build artifact and verify that it is a signed release APK (not a debug/unsigned build). Test it on real Android devices, including login, checkout, photo upload, notification behavior, foreground location, session handling, and Back navigation.
6. Upload the approved APK to **your own HTTPS downloads host** and add a public `Download RPF EATS for Android` hyperlink on the website. Record version, package ID and signing key securely. Use the **same signing key** for future updates.

The GitHub Actions workflow is only a prepared release path; it has **not** been run or proven to produce a signed APK in this environment, and it needs your real HTTPS URL and release keystore.

## Before serving real customers
- Add supported transactional notifications and account recovery (not included in this build).
- Review tax law, consumer obligations, prohibited products, cancellation handling and operating terms for Jamaica.
- Audit data protection, secure backups, rate limiting and privacy notices.
- Configure accurate mapping/geocoding before selecting distance delivery charges; use flat fees until verified.
- Confirm company driver consent and supported Android background-location behavior before promising real-time background tracking.
- Load real listings and perform owner-led end-to-end acceptance testing.


## Store publication gate for update controls

The update controls are disabled by default and must remain disabled until RPF EATS is publicly published in BOTH Google Play and Apple’s App Store. No store listings were configured or verified during this repair, and an iPhone app/store submission was not created.

After independently verifying both public listings, configure `RPF_GOOGLE_PLAY_URL` with the official HTTPS Google Play details URL for package `com.carrycart.mobile`, `RPF_APP_STORE_URL` with the official HTTPS `apps.apple.com` listing ending in a numeric app ID, and `RPF_STORES_PUBLISHED=1` (or `true`). Set the publication flag only after checking both real listings; URL syntax alone does not prove publication. Missing/invalid URLs or an absent flag keep `/api/app-updates` disabled. The frontend also checks the gate before any screen update and does not expose test-APK installation as a store update.

The preview APK and `android-update.json` remain available separately for authorized Android testing after required emulator checks. They are served without browser caching. Future Android store releases still need the permanent private release key and proper version increments.
