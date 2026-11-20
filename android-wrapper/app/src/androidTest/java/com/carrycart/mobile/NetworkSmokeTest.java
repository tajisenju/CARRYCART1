package com.carrycart.mobile;

import static org.junit.Assert.*;

import android.app.Instrumentation;
import android.content.Intent;
import android.os.SystemClock;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.WebSettings;
import android.webkit.WebView;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import java.net.HttpURLConnection;
import java.net.URL;
import org.json.JSONObject;
import org.json.JSONTokener;
import org.junit.Test;
import org.junit.runner.RunWith;

/** Read-only production smoke test, executed inside the actual Android WebView. */
@RunWith(AndroidJUnit4.class)
public class NetworkSmokeTest {
    private final Instrumentation instrumentation = InstrumentationRegistry.getInstrumentation();
    private MainActivity activity;
    private WebView web;

    private String js(String expression) throws Exception {
        AtomicReference<String> result = new AtomicReference<>();
        CountDownLatch complete = new CountDownLatch(1);
        instrumentation.runOnMainSync(() -> web.evaluateJavascript(expression, value -> {
            result.set(value);
            complete.countDown();
        }));
        assertTrue("JavaScript callback timed out", complete.await(10, TimeUnit.SECONDS));
        return result.get();
    }

    private void waitFor(String expression) throws Exception {
        long deadline = SystemClock.elapsedRealtime() + 90000;
        while (SystemClock.elapsedRealtime() < deadline) {
            if ("true".equals(js(expression))) return;
            SystemClock.sleep(250);
        }
        fail("WebView condition timed out: " + expression + "; page=" + js("location.href"));
    }

    private void waitForSite() throws Exception {
        long deadline = SystemClock.elapsedRealtime() + 60000;
        Exception lastError = null;
        while (SystemClock.elapsedRealtime() < deadline) {
            HttpURLConnection connection = null;
            try {
                URL health = new URL(BuildConfig.CARRYCART_WEB_URL + "/api/health");
                connection = (HttpURLConnection) health.openConnection();
                connection.setConnectTimeout(5000);
                connection.setReadTimeout(5000);
                connection.setInstanceFollowRedirects(true);
                connection.setRequestMethod("GET");
                int status = connection.getResponseCode();
                if (status >= 200 && status < 400) return;
                lastError = new Exception("HTTP " + status);
            } catch (Exception error) {
                lastError = error;
            } finally {
                if (connection != null) connection.disconnect();
            }
            SystemClock.sleep(1000);
        }
        fail("Production site was not reachable before starting the WebView: " + lastError);
    }

    private void waitForError() {
        long deadline = SystemClock.elapsedRealtime() + 30000;
        while (SystemClock.elapsedRealtime() < deadline) {
            AtomicReference<Boolean> showing = new AtomicReference<>(false);
            instrumentation.runOnMainSync(() -> {
                View error = activity.findViewById(MainActivity.ERROR_PANEL_ID);
                showing.set(error != null && error.getVisibility() == View.VISIBLE);
            });
            if (showing.get()) return;
            SystemClock.sleep(200);
        }
        AtomicReference<String> state = new AtomicReference<>();
        instrumentation.runOnMainSync(() -> state.set("url=" + web.getUrl() +
            ", originalUrl=" + web.getOriginalUrl() + ", progress=" + web.getProgress() +
            ", panelVisibility=" + activity.findViewById(MainActivity.ERROR_PANEL_ID).getVisibility() +
            ", title=" + web.getTitle()));
        fail("Main-frame HTTP error did not show the native Retry screen: " + state.get());
    }

    @Test public void liveStorefrontAndApiUseSecureWebViewAndRecoverFromMainFrameError() throws Exception {
        waitForSite();
        Intent intent = new Intent(instrumentation.getTargetContext(), MainActivity.class);
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        activity = (MainActivity) instrumentation.startActivitySync(intent);
        try {
            instrumentation.runOnMainSync(() -> web = activity.findViewById(MainActivity.WEB_VIEW_ID));
            assertNotNull(web);
            instrumentation.runOnMainSync(() -> {
                assertTrue(web.getSettings().getJavaScriptEnabled());
                assertTrue(web.getSettings().getDomStorageEnabled());
                assertFalse(web.getSettings().getAllowFileAccess());
                assertEquals(WebSettings.MIXED_CONTENT_NEVER_ALLOW, web.getSettings().getMixedContentMode());
                assertTrue(CookieManager.getInstance().acceptCookie());
                assertFalse(CookieManager.getInstance().acceptThirdPartyCookies(web));
            });
            waitFor("document.readyState==='complete' && document.body && " +
                "document.body.innerText.indexOf('RPF EATS')>=0 && " +
                "!!document.querySelector('[data-action=login][data-role=customer]')");
            assertTrue(js("navigator.userAgent").contains("RpfEatsAndroid/"));
            js("window.__nativeProbe=null;Promise.all([fetch('/api/health',{cache:'no-store'}).then(r=>r.status)," +
                "fetch('/api/me',{credentials:'same-origin',cache:'no-store'}).then(async r=>({status:r.status,body:await r.json()}))," +
                "fetch('/api/products',{cache:'no-store'}).then(r=>r.status)," +
                "fetch('/api/owner/overview',{credentials:'same-origin',cache:'no-store'}).then(r=>r.status)])" +
                ".then(r=>window.__nativeProbe=JSON.stringify(r)).catch(e=>window.__nativeProbe=JSON.stringify({error:String(e)}));true");
            waitFor("window.__nativeProbe!==null");
            Object raw = new JSONTokener(js("window.__nativeProbe")).nextValue();
            org.json.JSONArray probe = new org.json.JSONArray((String)raw);
            assertEquals(200, probe.getInt(0));
            JSONObject me = probe.getJSONObject(1);
            assertEquals(200, me.getInt("status"));
            assertTrue(me.getJSONObject("body").isNull("user"));
            assertEquals(200, probe.getInt(2));
            assertEquals(401, probe.getInt(3));

            // Check the rendered Owner flow without attempting authentication or changing data.
            js("document.querySelector('[data-action=login][data-role=customer]').click();true");
            waitFor("!!document.querySelector('[data-action=auth-role][data-role=owner]')");
            js("document.querySelector('[data-action=auth-role][data-role=owner]').click();true");
            waitFor("!!document.querySelector('form[data-form=owner-code] input[name=code]')");
            assertEquals("1", js("document.querySelector('form[data-form=owner-code]').querySelectorAll('input').length"));

            // A failed image must not replace the entire app with the native error panel.
            js("var smokeImage=new Image();smokeImage.src='/static/__missing_android_smoke__.png';document.body.appendChild(smokeImage);true");
            SystemClock.sleep(1000);
            instrumentation.runOnMainSync(() -> {
                View error = activity.findViewById(MainActivity.ERROR_PANEL_ID);
                assertTrue(error == null || error.getVisibility() != View.VISIBLE);
            });

            instrumentation.runOnMainSync(() -> web.loadUrl(BuildConfig.CARRYCART_WEB_URL + "/__missing_android_main_frame__"));
            waitForError();
            instrumentation.runOnMainSync(() -> {
                View retry = activity.findViewById(MainActivity.RETRY_BUTTON_ID);
                assertNotNull(retry);
                assertTrue(retry.performClick());
            });
            waitForError();
            instrumentation.runOnMainSync(() -> web.loadUrl(BuildConfig.CARRYCART_WEB_URL));
            waitFor("document.readyState==='complete' && !!document.querySelector('[data-action=login][data-role=customer]')");
            instrumentation.runOnMainSync(() -> assertEquals(View.VISIBLE, web.getVisibility()));
            CountDownLatch cookieSaved = new CountDownLatch(1);
            AtomicReference<Boolean> saved = new AtomicReference<>(false);
            instrumentation.runOnMainSync(() -> CookieManager.getInstance().setCookie(
                BuildConfig.CARRYCART_WEB_URL,
                "rpf_native_upgrade_smoke=preserved; Path=/; Secure; SameSite=Lax; Max-Age=604800", value -> {
                    saved.set(value);
                    CookieManager.getInstance().flush();
                    cookieSaved.countDown();
                }));
            assertTrue(cookieSaved.await(10, TimeUnit.SECONDS));
            assertTrue(saved.get());
        } finally {
            instrumentation.runOnMainSync(() -> activity.finish());
        }
    }

    /** CI invokes this separately after adb install -r of the same signed APK. */
    @Test public void secureCookieSurvivesInPlaceReinstallation() throws Exception {
        waitForSite();
        Intent intent = new Intent(instrumentation.getTargetContext(), MainActivity.class);
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        activity = (MainActivity) instrumentation.startActivitySync(intent);
        try {
            instrumentation.runOnMainSync(() -> web = activity.findViewById(MainActivity.WEB_VIEW_ID));
            waitFor("document.readyState==='complete' && !!document.querySelector('[data-action=login][data-role=customer]')");
            AtomicReference<String> cookies = new AtomicReference<>();
            instrumentation.runOnMainSync(() -> cookies.set(CookieManager.getInstance().getCookie(BuildConfig.CARRYCART_WEB_URL)));
            assertNotNull("Reinstallation removed the WebView cookie store", cookies.get());
            assertTrue("Reinstallation removed the persisted secure cookie", cookies.get().contains("rpf_native_upgrade_smoke=preserved"));
            instrumentation.runOnMainSync(() -> {
                CookieManager.getInstance().setCookie(BuildConfig.CARRYCART_WEB_URL,
                    "rpf_native_upgrade_smoke=; Path=/; Secure; Max-Age=0");
                CookieManager.getInstance().flush();
            });
        } finally {
            instrumentation.runOnMainSync(() -> activity.finish());
        }
    }
}
