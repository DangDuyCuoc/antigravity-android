package com.agy.ui;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.graphics.Color;
import android.util.DisplayMetrics;
import android.view.WindowManager;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.LinearLayout;
import android.widget.Toast;

import com.agy.core.CoreServerService;
import com.agy.core.CustomProviderProxy;

/**
 * Displays the embedded LandmineHQ Antigravity Model Manager WebUI inside a secure
 * native dialog so the user can add/edit API providers, discover models, test keys,
 * and manage Google Account Pools directly inside the Android app.
 */
public final class CustomProviderManagerDialog {

    private CustomProviderManagerDialog() {}

    @SuppressLint("SetJavaScriptEnabled")
    public static void show(Activity host) {
        if (!CustomProviderProxy.isInstalled(host)) {
            ModelGatewayDialog.show(host);
            return;
        }

        if (!CustomProviderProxy.isRunning()) {
            Toast.makeText(host, "Đang khởi động Custom Providers Proxy...", Toast.LENGTH_SHORT).show();
            new Thread(() -> {
                boolean ok = CustomProviderProxy.ensureStartedSync(host, 5000);
                host.runOnUiThread(() -> {
                    if (ok) openWebDialog(host);
                    else Toast.makeText(host, "Chưa bật được Proxy (50999). Thử mở lại sau vài giây.", Toast.LENGTH_LONG).show();
                });
            }, "CustomProviderProxyBoot").start();
            return;
        }

        openWebDialog(host);
    }

    @SuppressLint("SetJavaScriptEnabled")
    private static void openWebDialog(Activity host) {
        String mgmtUrl = CustomProviderProxy.getManagementUrl(host);
        if (mgmtUrl == null) {
            Toast.makeText(host, "Không tìm thấy state.json của Proxy.", Toast.LENGTH_SHORT).show();
            return;
        }

        DisplayMetrics dm = host.getResources().getDisplayMetrics();
        int webHeight = Math.round(dm.heightPixels * 0.74f);

        LinearLayout container = new LinearLayout(host);
        container.setOrientation(LinearLayout.VERTICAL);
        container.setBackgroundColor(Color.parseColor("#121314"));

        WebView webView = new WebView(host);
        WebSettings ws = webView.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setDatabaseEnabled(true);
        ws.setUseWideViewPort(true);
        ws.setLoadWithOverviewMode(true);
        ws.setBuiltInZoomControls(false);
        ws.setAllowFileAccess(false);
        ws.setAllowContentAccess(false);
        webView.setBackgroundColor(Color.parseColor("#121314"));
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                if (url != null && url.startsWith("http://127.0.0.1:")) {
                    return false;
                }
                return true;
            }
        });
        webView.loadUrl(mgmtUrl);
        container.addView(webView, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, webHeight));

        AlertDialog dialog = new AlertDialog.Builder(host)
                .setTitle("Custom Providers & APIs")
                .setView(container)
                .setPositiveButton("Lưu & Làm mới Model", (d, w) -> {
                    Toast.makeText(host, "Đang đồng bộ danh sách model...", Toast.LENGTH_SHORT).show();
                    CoreServerService.requestRelaunch(host.getApplicationContext());
                })
                .setNegativeButton("Đóng", null)
                .create();

        dialog.setOnDismissListener(d -> {
            try {
                webView.stopLoading();
                webView.destroy();
            } catch (Exception ignored) {}
        });

        if (dialog.getWindow() != null) {
            dialog.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        }
        dialog.show();
    }
}
