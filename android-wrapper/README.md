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
