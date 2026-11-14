package com.carrycart.mobile;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.CookieManager;
import android.webkit.GeolocationPermissions;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.TextView;

/*
 * HTTPS WebView shell for the hosted CarryCart Python website.
 * This is Android Studio source, NOT a compiled or signed APK.
 * User-opt-in GPS works only while web content is running in the foreground.
 */
public class MainActivity extends Activity {
    private static final int REQUEST_FILE = 54;
    private static final int REQUEST_LOCATION = 55;
    private WebView web;
    private ValueCallback<Uri[]> fileSelection;
    private GeolocationPermissions.Callback geoCallback;
    private String geoOrigin;
    private String allowedHost;

    @Override public void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        Uri site = Uri.parse(BuildConfig.CARRYCART_WEB_URL);
        allowedHost = site.getHost();
        if (allowedHost == null || allowedHost.equals("example.invalid")) {
            TextView warning = new TextView(this);
            warning.setPadding(35,70,35,35);
            warning.setText("CarryCart has not been published. Configure a real HTTPS website address before building your Android APK.");
            setContentView(warning);
            return;
        }
        web = new WebView(this);
        setContentView(web);
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web,false);
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if ("https".equalsIgnoreCase(uri.getScheme()) && allowedHost.equalsIgnoreCase(uri.getHost())) return false;
                try { startActivity(new Intent(Intent.ACTION_VIEW,uri)); } catch(Exception ignored) {}
                return true;
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                if (fileSelection != null) fileSelection.onReceiveValue(null);
                fileSelection = callback;
                try {
                    Intent chooser = params.createIntent();
                    chooser.setType("image/*");
                    startActivityForResult(chooser,REQUEST_FILE);
                    return true;
                } catch(Exception e) {
                    fileSelection=null;
                    return false;
                }
            }
            @Override public void onGeolocationPermissionsShowPrompt(String origin, GeolocationPermissions.Callback callback) {
                Uri uri=Uri.parse(origin);
                if (!"https".equalsIgnoreCase(uri.getScheme()) || !allowedHost.equalsIgnoreCase(uri.getHost())) {
                    callback.invoke(origin,false,false);return;
                }
                if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)==PackageManager.PERMISSION_GRANTED ||
                    checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION)==PackageManager.PERMISSION_GRANTED) {
                    callback.invoke(origin,true,false);return;
                }
                geoOrigin=origin;geoCallback=callback;
                requestPermissions(new String[]{Manifest.permission.ACCESS_FINE_LOCATION,Manifest.permission.ACCESS_COARSE_LOCATION},REQUEST_LOCATION);
            }
        });
        web.loadUrl(BuildConfig.CARRYCART_WEB_URL);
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
            for(int result:results) if (result==PackageManager.PERMISSION_GRANTED) approved=true;
            geoCallback.invoke(geoOrigin,approved,false);
            geoCallback=null;geoOrigin=null;
        }
    }
    @Override public void onBackPressed() {
        if (web!=null && web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }
    @Override protected void onDestroy() {
        if (web!=null) {web.destroy();web=null;}
        super.onDestroy();
    }
}
