# RPF EATS — Local finds, delivered.

A working, mobile-friendly Jamaican marketplace with Python WSGI, SQLite, HTML, CSS and vanilla JavaScript. The source includes a separate customer marketplace, owner dashboard and driver dashboard, optional **Shop for Me** limited to RPF EATS-listed products, pickup/delivery at checkout, and a fictional demo sandbox.

**State:** local-tested web application. No live domain or signed Android APK is included; `android-wrapper/` contains an Android Studio **source project** awaiting an HTTPS deployment and Android build/signing. Production services such as email/real push notifications, mapping provider, recovery email and background GPS need integrations before commercial release. Review the limitations below before accepting real orders.

## Run locally (Python 3.10+)

```bash
cd carrycart
python -m pip install -r requirements.txt
python app.py init
python app.py create-owner
python app.py run --host 127.0.0.1 --port 8000
```

Visit `http://127.0.0.1:8000`. The CLI will privately prompt for the owner email, name, a password (minimum 10 characters), and owner access code (minimum 7 characters). You cannot register an owner from the public website.

In development, the **Explore demo** button appears on the sign-in dialog. It offers one-click Customer, Driver and Owner roles with fictional listings. The demo uses a separate SQLite database and is *shared* among users of this instance. Use no real personal details or payment information. Delete the `instance/carrycart_demo.sqlite3` file when you want to reset demo data. Do not create real customer orders in demo mode.

To disable all demo entry points locally: `DEMO_ENABLED=0 python app.py run`.

## Quick Windows setup

After extracting the ZIP on Windows, run **`setup_windows.bat` once** to install the Python dependency and create your private owner login. Then run **`run_windows.bat`** to start the localhost web app. These scripts do not publish the app or produce an APK.

## Test

```bash
python -m unittest discover -s tests -v
node --check static/app.js      # optional, if Node is installed
```

The 11-test integration suite covers customer/owner/driver authorization, order isolation, demo-vs-production isolation, pickup/delivery math, tax and stock, Shop for Me approval and budget changes, out-of-stock substitutions and skip policy, driver assignment, cancellation handling, GPS permissions, proof of delivery, and receipt validation. The frontend was also exercised through a headless browser using an in-process WSGI bridge.

## Owner configuration

After the private owner login, open **Owner Studio**:

- **Products:** Add, edit and archive product listings; prices and quantities are stored in J$.
- **Orders:** Approve requests, prepare pickup orders, assign delivery drivers, review cancellations and record actual in-person payments.
- **Drivers:** Create/suspend company driver accounts. Public driver signup stays off unless you explicitly enable it; the owner must review every application. Driver earnings are not tracked.
- **Business settings:** Set tax (on subtotal + delivery), flat/distance delivery rates, optional Shop for Me service fee, driver assignment mode, optional GPS sharing, proof of delivery, shopping receipts and substitutions policy.
- **Appearance:** Customize name, message, logo, cover, colors and a photo collage draft, then publish.

**Shop for Me** applies **only to products listed on RPF EATS**, has an owner-approved maximum shopping budget, and always uses driver delivery. Company-funded or customer-funded purchases are supported as selectable request methods. The service can be disabled without affecting regular checkout.

**Standard checkout** offers **Pickup** (no delivery fee) or **Delivery** (company driver). It does *not* create a separate standalone package-delivery service. Payments are made in person; RPF EATS doesn't collect card data or process electronic payments.

**Cancelations:** customers cancel before work begins at no charge. After work starts, the owner must review the request; there are no cancellation fees. Already-purchased Shop for Me costs remain a case-by-case owner decision consistent with previously agreed terms.

## Production deployment

A Docker deployment path and a signed-APK GitHub Actions release workflow are supplied. See [DEPLOYMENT.md](DEPLOYMENT.md) for persistent storage, secrets, private owner setup, backups, live-domain verification, and Android release instructions. **Neither public hosting nor an APK build has been performed.**


This local project **has not been deployed**. Do not treat the localhost link as shareable on the Internet.

You need a hosting provider supporting persistent Python processes and writable persistent storage, plus HTTPS and backups for the SQLite database and user-uploaded images. Set `CARRYCART_DATA_DIR=/data` for a persistent volume mounted at `/data`; otherwise data remains in `instance/` under the project directory. The bundled `wsgiref` server is **for local testing only**; use Gunicorn or a production-quality WSGI server with a properly configured HTTPS proxy.

```bash
export APP_ENV=production
export APP_SECRET='a_unique_strong_random_secret_at_least_32_chars_long'
export DEMO_ENABLED=0
python -m pip install -r requirements.txt gunicorn
python app.py init
python app.py create-owner   # only once, from a secure server session
# Example only; configure reverse proxy, persistent disk and HTTPS:
gunicorn app:application --workers 2 --bind 127.0.0.1:8000
```

**Never commit** `instance/`, SQLite files, uploaded customer images, secrets, environment files, passwords or signing keys. The `.gitignore` lists these items but is not a substitute for access controls and backups. Owner login sessions require secure HTTPS cookies in `APP_ENV=production`.

### Distance pricing

By default, the owner chooses a flat delivery fee. Distance pricing requires accurate pickup and delivery coordinates **and an HTTPS OSRM-compatible routing provider** specified by `ROUTING_API_URL` (for example an operator-controlled routing backend URL without a trailing `/`). The app requests the actual driving route and rejects a delivery order if no verified route is available; it never calls a straight-line estimate a road distance. Before launch, integrate a geocoder/address picker so delivery-location coordinates reliably match the entered address. Map tiles rely on OpenStreetMap when available.

### Android

See [`android-wrapper/README.md`](android-wrapper/README.md). A ready-to-configure Android Studio WebView wrapper is supplied, but **no APK has been compiled, signed or hosted**. A publicly accessible Python web backend must be deployed first. For now, a browser can install the HTTPS-hosted site as a progressive web app when supported.

## Security notes

- PBKDF2-SHA256 salted password and owner-code hashes, no public owner creation, random DB-backed session tokens.
- Backend role checks for all business mutations and order/private-image access, CSRF checks, SameSite / HttpOnly cookies and HTTPS `Secure` cookies in production.
- Server-side inventory reservation and authoritative prices, tax and delivery calculations, transaction-backed order creation.
- Image uploads accept validated JPEG/PNG/WebP only; maximum 5 MB and 6000×6000 pixels, random filenames, public vs private attachment separation.
- Production disables the demo endpoints even when `DEMO_ENABLED=1` is set.
- Sharing a demo with real people should be accompanied by the in-app fictional-data warning.

## Known remaining work for a commercial launch

- **No public HTTPS deployment or downloadable signed APK yet.** These require your hosting choice and Android signing/release setup.
- **No automatic email, WhatsApp or background push notifications.** The active website polls order changes while open.
- **Web GPS is foreground-only** and opt-in; location updates may stop when mobile browsers or the wrapper background. A true always-on courier tracker needs a native Android location service.
- **Distance pricing** needs a live routing provider and address-to-coordinates validation before enabling it.
- **Out-of-stock handling** supports reporting by an assigned shopper, required owner/customer review, skip or replacement using listed products only, stock reconciliation, and tax/total updates. Additional purchase-approval rules and physical stock audits should be reviewed before launch.
- **Account recovery, address book, payment disputes, refund settlement, tax-law review and reliable messaging** need production integrations and testing.
- **Multi-seller accounting/settlement** is not implemented: `owner_label` identifies a seller on a listing, but seller balances and payout management are outside initial scope.
- SQLite is suitable for an initial low-traffic deployment, but high concurrency may require PostgreSQL and a migration plan.

## Project files

- `app.py` – dependency-light Python WSGI and SQLite backend
- `static/index.html`, `static/styles.css`, `static/app.js` – responsive web app
- `static/images/*.svg` – fictional illustration assets
- `static/manifest.webmanifest`, `static/sw.js` – PWA shell (private data not cached)
- `tests/test_carrycart.py` – integration tests
- `android-wrapper/` – Android Studio source for eventual link-download APK
- `Dockerfile`, `railway.json` – deployment configuration for a Python-compatible container host
- `DEPLOYMENT.md` – full website and Android release instructions
- `.github/workflows/android-release.yml` – signed APK build workflow requiring private signing secrets

## Android test APK (debug-signed)

A test APK built from the Android wrapper source is available in the repository at `static/RPF-EATS-Android-Test.apk`. Once this source revision is deployed, the direct HTTPS download URL is:

`https://carrycart-web-production.up.railway.app/static/RPF-EATS-Android-Test.apk`

This is a **debug-signed test build**, not a production release. It opens the live RPF EATS website inside an Android WebView; do not distribute it commercially as a final signed release. A permanent release signing key, on-device acceptance testing and production readiness checks are still required.

## Owner Studio app branding

Owner Studio → **App Branding** allows only the owner to upload a logo for the in-app storefront and, separately, an icon for the Android launcher. Images are validated (PNG, JPEG, WebP, 5 MB maximum) and stored on the persistent volume. Publishing the storefront logo updates branding inside the web app. The PWA manifest and icon endpoints update to the selected icon.

The Android home-screen icon is **embedded in each APK**; it cannot change on already-installed Android apps from a website setting alone. After saving the Android icon, use the **Open Android APK builder** link in Owner Studio and run the workflow to compile the new icon into a new Android test APK. Install the new APK on the device. A final commercial APK still requires a permanent release signing key.

## RPF EATS naming update

The customer-facing product is named **RPF EATS**, including the website, PWA and Android app label. Historical internal names remain in the GitHub repository, Railway service URL, Android package ID `com.carrycart.mobile`, SQLite filename and existing environment-variable names to preserve compatibility. The published test APK is `static/RPF-EATS-Android-Test.apk` after the Android workflow completes. Reinstall the new debug-signed APK if Android rejects upgrading across different CI debug signing keys.

### Branding change to RPF EATS
The storefront, PWA and Android display name are now **RPF EATS**. The existing repository (`tajisenju/CARRYCART1`), Railway domain, SQLite storage and Android package identifier (`com.carrycart.mobile`) remain unchanged to protect existing installs and data. Previous test-APK links redirect to `static/RPF-EATS-Android-Test.apk` on the hosted site.

### Current RPF EATS Android testing build

The test APK has been compiled by GitHub Actions and is packaged as `static/RPF-EATS-Android-Test.apk` (Android display name **RPF EATS**). The public download requires a successful Railway deployment of the commit containing the APK; use the verification workflow before sharing it. This is debug-signed and intended for testing only.

## Owner Dashboard and customer registrations

The private RPF EATS **Owner** code-only sign-in opens **Owner Dashboard** (no public owner registration). The dashboard shows total customer registrations, recent sign-ups, total orders, orders needing review, active/completed orders, and Shop for Me counts. The **Customers** tab lets the Owner search all registered customer names and email addresses, including customers who have never ordered, with paginated history. Passwords and Owner codes are not sent to the dashboard. The **Shop for Me** tab lists all requests with filters for review, active and completed jobs, and reuses existing approval, assignment, spending and shortage-resolution actions. Other Owner Studio tabs for Orders, Products, Drivers, Business Settings, Appearance and App Branding remain available.

Customer sign-ups are saved in the persistent database and can be seen immediately on refresh. When Owner Studio is open, it also checks periodically for new registrations and updated business counts. It does **not** send email, SMS or push alerts to the Owner for every signup. Customer account and order endpoints remain scoped to the authenticated customer; Owner-only endpoints enforce the Owner role on the server.
