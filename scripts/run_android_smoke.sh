#!/usr/bin/env bash
set -euo pipefail

# Keep diagnostics inside the running emulator's lifetime, including on failure.
trap 'timeout 10s adb logcat -d > android-logcat.txt || true' EXIT

apk=compiled/app/build/outputs/apk/debug/app-debug.apk
test_apk=compiled/app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk
runner=com.carrycart.mobile.test/androidx.test.runner.AndroidJUnitRunner
suite=com.carrycart.mobile.NetworkSmokeTest
adb install -r "$apk"
adb install -r "$test_apk"
adb shell dumpsys webviewupdate | tee webview-provider.txt
adb shell am instrument -w -r -e class "$suite#liveStorefrontAndApiUseSecureWebViewAndRecoverFromMainFrameError" "$runner" | tee instrumentation-results.txt
grep -q 'OK (1 test)' instrumentation-results.txt
if grep -qE 'FAILURES|INSTRUMENTATION_FAILED|Process crashed' instrumentation-results.txt; then exit 1; fi

# Exercise Android's same-signature replacement path while preserving app data.
adb install -r "$apk"
adb shell am instrument -w -r -e class "$suite#secureCookieSurvivesInPlaceReinstallation" "$runner" | tee -a instrumentation-results.txt
test "$(grep -c 'OK (1 test)' instrumentation-results.txt)" -eq 2
if grep -qE 'FAILURES|INSTRUMENTATION_FAILED|Process crashed' instrumentation-results.txt; then exit 1; fi
