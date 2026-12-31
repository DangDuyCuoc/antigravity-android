package com.agy.ui;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.Dialog;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.Window;
import android.view.WindowManager;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import com.agy.core.CoreServerService;
import com.agy.core.CustomProviderProxy;

/**
 * Full-screen edge-to-edge Model Manager sheet (backup shortcut from the bottom
 * model picker). The primary UI is also mounted natively inside Settings -> Models & Usage.
 */
public final class CustomProviderManagerDialog {

    private CustomProviderManagerDialog() {}

    @SuppressLint("SetJavaScriptEnabled")
    public static void show(Activity host) {
        if (!CustomProviderProxy.isInstalled(host)) {
            android.widget.Toast.makeText(host, "Custom Provider Proxy chưa sẵn sàng.", android.widget.Toast.LENGTH_SHORT).show();
            return;
        }

        if (!CustomProviderProxy.isRunning()) {
            Toast.makeText(host, "Đang khởi động Model Manager Proxy...", Toast.LENGTH_SHORT).show();
            new Thread(() -> {
                boolean ok = CustomProviderProxy.ensureStartedSync(host, 5000);
                host.runOnUiThread(() -> {
                    if (ok) openFullScreenSheet(host);
                    else Toast.makeText(host, "Chưa bật được Proxy (50999). Thử mở lại sau vài giây.", Toast.LENGTH_LONG).show();
                });
            }, "CustomProviderProxyBoot").start();
            return;
        }

        openFullScreenSheet(host);
    }

    private static int dp(Activity host, int dp) {
        return Math.round(TypedValue.applyDimension(
                TypedValue.COMPLEX_UNIT_DIP, dp, host.getResources().getDisplayMetrics()));
    }

    @SuppressLint("SetJavaScriptEnabled")
    private static void openFullScreenSheet(Activity host) {
        String mgmtUrl = CustomProviderProxy.getManagementUrl(host);
        if (mgmtUrl == null) {
            Toast.makeText(host, "Không tìm thấy state.json của Proxy.", Toast.LENGTH_SHORT).show();
            return;
        }

        final Dialog dialog = new Dialog(host, android.R.style.Theme_Black_NoTitleBar_Fullscreen);
        dialog.requestWindowFeature(Window.FEATURE_NO_TITLE);

        LinearLayout root = new LinearLayout(host);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.parseColor("#111318"));

        // Sleek dark native top bar
        LinearLayout topBar = new LinearLayout(host);
        topBar.setOrientation(LinearLayout.HORIZONTAL);
        topBar.setGravity(Gravity.CENTER_VERTICAL);
        topBar.setBackgroundColor(Color.parseColor("#171A21"));
        topBar.setPadding(dp(host, 12), dp(host, 10), dp(host, 12), dp(host, 10));

        TextView closeBtn = new TextView(host);
        closeBtn.setText("←");
        closeBtn.setTextColor(Color.parseColor("#E7E9ED"));
        closeBtn.setTextSize(TypedValue.COMPLEX_UNIT_SP, 20);
        closeBtn.setPadding(dp(host, 8), dp(host, 4), dp(host, 14), dp(host, 4));
        closeBtn.setOnClickListener(v -> dialog.dismiss());
        topBar.addView(closeBtn);

        TextView title = new TextView(host);
        title.setText("Models & Providers");
        title.setTextColor(Color.parseColor("#F1F5F9"));
        title.setTextSize(TypedValue.COMPLEX_UNIT_SP, 16);
        title.setTypeface(null, Typeface.BOLD);
        LinearLayout.LayoutParams titleLp = new LinearLayout.LayoutParams(
                0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        topBar.addView(title, titleLp);

        TextView syncBtn = new TextView(host);
        syncBtn.setText("Sync & Reload");
        syncBtn.setTextColor(Color.WHITE);
        syncBtn.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        syncBtn.setTypeface(null, Typeface.BOLD);
        syncBtn.setPadding(dp(host, 12), dp(host, 6), dp(host, 12), dp(host, 6));
        GradientDrawable pill = new GradientDrawable();
        pill.setColor(Color.parseColor("#2563EB"));
        pill.setCornerRadius(dp(host, 16));
        syncBtn.setBackground(pill);
        syncBtn.setOnClickListener(v -> {
            Toast.makeText(host, "Đang đồng bộ danh sách model...", Toast.LENGTH_SHORT).show();
            dialog.dismiss();
            CoreServerService.requestRelaunch(host.getApplicationContext());
        });
        topBar.addView(syncBtn);

        root.addView(topBar, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT));

        View divider = new View(host);
        divider.setBackgroundColor(Color.parseColor("#262B36"));
        root.addView(divider, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(host, 1)));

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
        webView.setBackgroundColor(Color.parseColor("#111318"));
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                if (url != null && url.startsWith("http://127.0.0.1:")) {
                    return false;
                }
                if (url != null && (url.startsWith("https://") || url.startsWith("http://"))) {
                    try {
                        host.startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
                    } catch (Exception ignored) {}
                }
                return true;
            }
        });
        webView.loadUrl(mgmtUrl);
        root.addView(webView, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f));

        dialog.setContentView(root);
        dialog.setOnDismissListener(d -> {
            try {
                webView.stopLoading();
                webView.destroy();
            } catch (Exception ignored) {}
        });

        Window w = dialog.getWindow();
        if (w != null) {
            w.setLayout(WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.MATCH_PARENT);
            w.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        }
        dialog.show();
    }
}
