package com.carrycart.mobile;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Bundle;
import android.util.Log;
import android.view.Gravity;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.GeolocationPermissions;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.SslErrorHandler;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;
import java.util.Locale;

/** HTTPS shell: website requests and authentication stay in the same WebView origin. */
public class MainActivity extends Activity {
    private static final int REQUEST_FILE = 54;
    private static final int REQUEST_LOCATION = 55;
    static final int WEB_VIEW_ID = View.generateViewId();
    static final int RETRY_BUTTON_ID = View.generateViewId();
    static final int ERROR_PANEL_ID = View.generateViewId();
    private WebView web;
    private FrameLayout content;
    private LinearLayout errorPanel;
    private TextView errorMessage;
    private ValueCallback<Uri[]> fileSelection;
    private GeolocationPermissions.Callback geoCallback;
    private String geoOrigin;
    private Uri site;
    private String retryUrl;
    private String failedUrl;
    private boolean loadFailed;

    @Override public void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        site = Uri.parse(BuildConfig.CARRYCART_WEB_URL);
        if (!"https".equalsIgnoreCase(site.getScheme()) || site.getHost() == null ||
                site.getHost().equals("example.invalid") || site.getUserInfo() != null) {
            TextView warning = new TextView(this);
            warning.setPadding(35,70,35,35);
            warning.setText("RPF EATS has not been published. Configure a real HTTPS website address before building your Android APK.");
            setContentView(warning);
            return;
        }
        retryUrl = BuildConfig.CARRYCART_WEB_URL;
        content = new FrameLayout(this);
        setContentView(content);
        errorPanel = new LinearLayout(this);
        errorPanel.setId(ERROR_PANEL_ID);
        errorPanel.setContentDescription("RPF EATS connection error");
        errorPanel.setOrientation(LinearLayout.VERTICAL);
        errorPanel.setGravity(Gravity.CENTER);
        int padding = Math.round(24 * getResources().getDisplayMetrics().density);
        errorPanel.setPadding(padding,padding,padding,padding);
        errorPanel.setBackgroundColor(0xfffafafa);
        TextView title = new TextView(this);
        title.setText("Unable to open RPF EATS");
        title.setTextSize(22);
        title.setGravity(Gravity.CENTER);
        errorPanel.addView(title);
        errorMessage = new TextView(this);
        errorMessage.setTextSize(16);
        errorMessage.setGravity(Gravity.CENTER);
        errorMessage.setPadding(0,padding,0,padding);
        errorPanel.addView(errorMessage);
        Button retry = new Button(this);
        retry.setId(RETRY_BUTTON_ID);
        retry.setText("Try again");
        retry.setContentDescription("Retry loading RPF EATS");
        retry.setOnClickListener(view -> {
            if (web == null) createWebView();
            String target = retryUrl;
            if (BuildConfig.DEBUG) Log.d("RpfEatsWeb", "Retry " + Uri.parse(target).getPath());
            // Cancel the old provisional/error-page load before starting another request.
            web.stopLoading();
            loadFailed = false;
            failedUrl = null;
            errorPanel.setVisibility(View.GONE);
            web.setVisibility(View.VISIBLE);
            web.loadUrl(target);
        });
        errorPanel.addView(retry);
        errorPanel.setVisibility(View.GONE);
        content.addView(errorPanel,new FrameLayout.LayoutParams(-1,-1));
        createWebView();
        if (savedInstanceState == null || web.restoreState(savedInstanceState) == null) {
            web.loadUrl(retryUrl);
        }
    }

    private boolean isTrustedSite(Uri uri) {
        int port = uri.getPort() == -1 ? 443 : uri.getPort();
        int sitePort = site.getPort() == -1 ? 443 : site.getPort();
        return "https".equalsIgnoreCase(uri.getScheme()) &&
                site.getHost().equalsIgnoreCase(uri.getHost()) && port == sitePort && uri.getUserInfo() == null;
    }

    private void openExternal(Uri uri) {
        String scheme = uri.getScheme();
        if (!"https".equalsIgnoreCase(scheme) && !"http".equalsIgnoreCase(scheme) &&
                !"tel".equalsIgnoreCase(scheme) && !"mailto".equalsIgnoreCase(scheme)) return;
        try {
            startActivity(new Intent(Intent.ACTION_VIEW,uri).addCategory(Intent.CATEGORY_BROWSABLE));
        } catch (Exception ignored) {
            Toast.makeText(this,"No app is available to open this link.",Toast.LENGTH_LONG).show();
        }
    }

    private void showLoadError(String message) {
        loadFailed = true;
        failedUrl = retryUrl;
        errorMessage.setText(message);
        errorPanel.setVisibility(View.VISIBLE);
        if (web != null) web.setVisibility(View.INVISIBLE);
    }

    private void createWebView() {
        web = new WebView(this);
        web.setId(WEB_VIEW_ID);
        web.setContentDescription("RPF EATS storefront");
        content.addView(web,0,new FrameLayout.LayoutParams(-1,-1));
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setUserAgentString(settings.getUserAgentString() + " RpfEatsAndroid/" +
                BuildConfig.VERSION_NAME + " (" + BuildConfig.VERSION_CODE + ")");
        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web,false);
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view,WebResourceRequest request) {
                if (!request.isForMainFrame()) return false;
                Uri uri = request.getUrl();
                if (isTrustedSite(uri)) {
                    String path = uri.getPath();
                    if (path == null || !path.toLowerCase(Locale.ROOT).endsWith(".apk")) return false;
                    // Android's browser and installer keep control of APK approval.
                    openExternal(uri);
                    return true;
                }
                openExternal(uri);
                return true;
            }
            @Override public void onPageStarted(WebView view,String url,Bitmap favicon) {
                Uri started = Uri.parse(url);
                boolean trusted = isTrustedSite(started);
                if (trusted) retryUrl = url;
                if (BuildConfig.DEBUG) Log.d("RpfEatsWeb", "Started " + Uri.parse(url).getPath());
                // WebView can deliver HTTP errors before onPageStarted. Keep that error
                // visible until Retry or a different trusted page starts navigating.
                if (loadFailed && (!trusted || (failedUrl != null &&
                        Uri.parse(failedUrl).buildUpon().fragment(null).build().equals(
                                started.buildUpon().fragment(null).build())))) return;
                loadFailed = false;
                failedUrl = null;
                errorPanel.setVisibility(View.GONE);
                view.setVisibility(View.VISIBLE);
            }
            @Override public void onPageFinished(WebView view,String url) {
                if (BuildConfig.DEBUG) Log.d("RpfEatsWeb", "Finished " + Uri.parse(url).getPath());
                CookieManager.getInstance().flush();
            }
            @Override public void onReceivedError(WebView view,WebResourceRequest request,WebResourceError error) {
                if (!request.isForMainFrame()) return;
                if (isTrustedSite(request.getUrl())) retryUrl = request.getUrl().toString();
                if (BuildConfig.DEBUG) Log.d("RpfEatsWeb", "Main error " + error.getErrorCode() + " " + request.getUrl().getPath());
                String message;
                switch (error.getErrorCode()) {
                    case ERROR_HOST_LOOKUP:
                        message = "The RPF EATS server address could not be reached. Check your connection and try again.";
                        break;
                    case ERROR_TIMEOUT:
                        message = "The RPF EATS server took too long to respond. Try again in a moment.";
                        break;
                    case ERROR_FAILED_SSL_HANDSHAKE:
                        message = "A secure connection could not be established. Check your phone's date and time and try again.";
                        break;
                    default:
                        message = "RPF EATS could not connect to its server. Your Wi-Fi may still be connected. Try again in a moment.";
                }
                showLoadError(message);
            }
            @Override public void onReceivedHttpError(WebView view,WebResourceRequest request,WebResourceResponse response) {
                if (!request.isForMainFrame()) return;
                if (isTrustedSite(request.getUrl())) retryUrl = request.getUrl().toString();
                if (BuildConfig.DEBUG) Log.d("RpfEatsWeb", "Main HTTP " + response.getStatusCode() + " " + request.getUrl().getPath());
                showLoadError("The RPF EATS server returned an error (" + response.getStatusCode() + "). Try again in a moment.");
            }
            @Override public void onReceivedSslError(WebView view,SslErrorHandler handler,SslError error) {
                handler.cancel();
                // A failed image must not replace a working storefront with a full-screen error.
                Uri failed = Uri.parse(error.getUrl()).buildUpon().fragment(null).build();
                Uri current = Uri.parse(retryUrl).buildUpon().fragment(null).build();
                if (failed.equals(current)) {
                    showLoadError("The server's secure certificate could not be verified. Check your phone's date and time. The connection has been stopped to protect your account.");
                }
            }
            @Override public boolean onRenderProcessGone(WebView view,RenderProcessGoneDetail detail) {
                content.removeView(view);
                view.destroy();
                web = null;
                showLoadError("The app display stopped. Tap Try again to reopen RPF EATS.");
                return true;
            }
        });
        web.setDownloadListener((url,userAgent,disposition,mimeType,length) -> {
            Uri uri = Uri.parse(url);
            if (isTrustedSite(uri)) openExternal(uri);
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(WebView view,ValueCallback<Uri[]> callback,FileChooserParams params) {
                if (fileSelection != null) fileSelection.onReceiveValue(null);
                fileSelection = callback;
                try {
                    Intent chooser = params.createIntent();
                    chooser.setType("image/*");
                    startActivityForResult(chooser,REQUEST_FILE);
                    return true;
                } catch (Exception ignored) {
                    fileSelection = null;
                    return false;
                }
            }
            @Override public void onGeolocationPermissionsShowPrompt(String origin,GeolocationPermissions.Callback callback) {
                if (!isTrustedSite(Uri.parse(origin))) {
                    callback.invoke(origin,false,false);return;
                }
                if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)==PackageManager.PERMISSION_GRANTED ||
                        checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION)==PackageManager.PERMISSION_GRANTED) {
                    callback.invoke(origin,true,false);return;
                }
                if (geoCallback != null) geoCallback.invoke(geoOrigin,false,false);
                geoOrigin=origin;geoCallback=callback;
                requestPermissions(new String[]{Manifest.permission.ACCESS_FINE_LOCATION,Manifest.permission.ACCESS_COARSE_LOCATION},REQUEST_LOCATION);
            }
        });
    }

    @Override protected void onActivityResult(int requestCode,int resultCode,Intent data) {
        super.onActivityResult(requestCode,resultCode,data);
        if (requestCode==REQUEST_FILE && fileSelection!=null) {
            Uri[] selected = resultCode==RESULT_OK ? WebChromeClient.FileChooserParams.parseResult(resultCode,data) : null;
            fileSelection.onReceiveValue(selected);
            fileSelection=null;
        }
    }
    @Override public void onRequestPermissionsResult(int requestCode,String[] permissions,int[] results) {
        super.onRequestPermissionsResult(requestCode,permissions,results);
        if (requestCode==REQUEST_LOCATION && geoCallback!=null) {
            boolean approved=false;
            for (int result:results) if (result==PackageManager.PERMISSION_GRANTED) approved=true;
            geoCallback.invoke(geoOrigin,approved,false);
            geoCallback=null;geoOrigin=null;
        }
    }
    @Override protected void onSaveInstanceState(Bundle state) {
        if (web!=null && !loadFailed) web.saveState(state);
        super.onSaveInstanceState(state);
    }
    @Override protected void onPause() {
        if (web!=null) { CookieManager.getInstance().flush(); web.onPause(); }
        super.onPause();
    }
    @Override protected void onResume() {
        super.onResume();
        if (web!=null) web.onResume();
    }
    @Override public void onBackPressed() {
        if (web!=null && web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }
    @Override protected void onDestroy() {
        if (fileSelection!=null) { fileSelection.onReceiveValue(null); fileSelection=null; }
        if (geoCallback!=null) { geoCallback.invoke(geoOrigin,false,false); geoCallback=null; }
        if (web!=null) { content.removeView(web); web.destroy(); web=null; }
        super.onDestroy();
    }
}
