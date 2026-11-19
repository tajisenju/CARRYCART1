# RPF EATS Android wrapper — SOURCE ONLY

The Android folder is an Android Studio project that loads the **HTTPS-hosted** RPF EATS website. It is not a compiled APK. It does not include the Python backend. You must first deploy the Python website and database to a persistent HTTPS hosting environment.

1. Install Android Studio, Java 17, Android SDK 35, and Android Gradle Plugin-compatible Gradle (Android Studio provides these).
2. Open this folder as a project in Android Studio.
3. Supply the real RPF EATS website address with `-PcarrycartUrl=https://your-real-carrycart-domain.example` or the `CARRYCART_WEB_URL` environment variable. Do not leave `https://example.invalid` as the address.
4. Use Android Studio **Build → Generate Signed Bundle / APK → APK**, create a secure release keystore and **keep the keystore private**. Never publish an unsigned debug build as the final app.
5. Install and test the signed APK on Android devices: logins, checkout, photo uploads, location permission, foreground GPS, device Back navigation and updates.
6. Upload the resulting APK to your own HTTPS site, then link customers directly to it. Users may need to allow installation from their browser or file manager.

**Limitations:** This WebView wrapper does not provide continuous GPS tracking after the app is backgrounded; that would require a separately developed foreground service with explicit notification/permission controls. It also does not supply push notifications. It requires a live hosted server for all database operations. APK compilation and signing have not been performed in the current environment.

### Automated private release build

The repository also includes `.github/workflows/android-release.yml`. After the HTTPS site is actually deployed, put the signing key and passwords into the private GitHub repository's Actions secrets (see `../DEPLOYMENT.md`), then run the workflow with that website URL. The resulting artifact is **not automatically published to customers**; it must be tested and uploaded to an HTTPS download location. This workflow is prepared but not tested in the current environment.


The Android display name is **RPF EATS**, but the stable Android package ID remains `com.carrycart.mobile`. The GitHub source repository and Railway URL still retain their previous technical identifiers.

### Verified preview publication and updates

The preview workflow builds version 1.3.0 (code 4), runs the website regression suite, and installs the exact APK and its instrumented tests in an Android 15 (API 35) emulator. The device tests check the live HTTPS storefront, real WebView API requests, the code-only Owner form, cookie/security settings, subresource errors, and recovery from a main-frame error. They also reinstall the same signed APK in place and verify that a harmless secure cookie survives. They make no customer registrations, orders, settings changes, or Owner login attempts. Publication is blocked if any required check fails.

After those checks pass, the workflow commits the tested APK and `static/android-update.json` together. The JSON records its version, SHA-256, source commit, minimum SDK and tested Android API. The public download check compares the deployed APK bytes with the repository artifact. An emulator check does not verify a physical phone, foreground GPS permission behavior, file uploads, authenticated Owner sessions, checkout, or every Android version.

Future preview builds reuse `test-signing.jks`, a dedicated test signing identity retained in the private repository with the test password `android`. This key is intentionally for test builds only; keep real release signing keys in private Actions secrets. Earlier preview builds used a fresh runner debug key, so Android may require a one-time removal of the old test app before this version can be installed. That removal clears local WebView sessions; it does not delete server-side customers or orders. Do not uninstall until any unsent form content has been saved.

Settings update controls stay disabled until RPF EATS has verified published listings in BOTH Google Play and Apple’s App Store. They are disabled for the current preview. After verification, configure the two official store URLs and the explicit publication flag described in DEPLOYMENT.md; the controls then offer the official store links. Android test APK downloads remain a separate testing path. The app does not silently install packages. Keep the version code increasing and reuse the appropriate signing identity. Android 8/API 26 is the declared installation minimum, while the website requires a current Android System WebView/Chrome. Devices with an obsolete WebView are not covered by the Android 15 check.

### Connection recovery and updates

The wrapper keeps API calls, first-party cookies and Owner sign-in on the configured HTTPS website origin. It rejects unverified TLS certificates and mixed content. A failed main-page request has a **Try again** screen; an image or other subresource failure does not replace a working page. Cookies are flushed when the app pauses and page navigation is restored after Activity recreation. A terminated WebView renderer can be recreated with **Try again**.

The website Settings update button is currently disabled under the two-store publication gate. After both listings are verified and the gate is enabled, screen refreshes can load website changes without another APK. An Android wrapper update remains an APK installation: trusted HTTPS APK links open the browser/download manager and Android asks the user to approve installation. The app does not request silent installation or permission to install packages. An APK can update an installed copy only when its package ID and signing certificate match and its version code is newer. Old test APKs built with temporary debug keys may not have the same signing certificate; do not uninstall or clear app data merely to diagnose a connection problem.

The native user agent includes `RpfEatsAndroid/<versionName> (<versionCode>)` so website Settings can distinguish the installed shell from the current website version. Android 8.0 or newer and an enabled, up-to-date Android System WebView/Chrome provider are required. Foreground location, uploads, checkout, real Owner login, device-specific Wi-Fi behavior and installation approval still require device testing; a successful compilation alone does not verify those flows.
