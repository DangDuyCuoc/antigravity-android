package com.agy.ui.webview;

import android.annotation.SuppressLint;
import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.util.DisplayMetrics;
import android.util.Log;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.TextView;
import android.widget.Toast;

import com.agy.ui.MainActivity;
import com.agy.util.ViewParams;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.Map;

/**
 * Dual-Engine host for the built-in Free AI Agent (web_agent.py on 127.0.0.1:5050).
 * Keeps the primary Antigravity WebView alive in the background while allowing
 * 1-tap switching to the Free AI Agent (with context handoff when Gemini quota runs out).
 * Pure Android API 28 (no AndroidX).
 */
public final class FreeAgentHost {

    private static final String TAG = "FreeAgentHost";
    public static final int PORT = 5050;
    public static final String BASE_URL = "http://127.0.0.1:" + PORT + "/";
    private static final String HEALTH_URL = "http://127.0.0.1:" + PORT + "/api/sessions";
    private static final String PREFS_NAME = "agy_free_agent_prefs";
    private static final String KEY_BTN_X = "btn_x";
    private static final String KEY_BTN_Y = "btn_y";

    private static final String LOADING_HTML =
            "<!doctype html><html><head><meta charset='utf-8'>"
            + "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            + "<style>body{margin:0;height:100vh;display:flex;flex-direction:column;align-items:center;"
            + "justify-content:center;background:#0b0e17;color:#e2e8f0;font-family:sans-serif;text-align:center;padding:24px;}"
            + ".spin{width:34px;height:34px;border:3px solid #1e293b;border-top-color:#38bdf8;"
            + "border-radius:50%;animation:s 0.8s linear infinite;margin-bottom:14px;}"
            + "@keyframes s{to{transform:rotate(360deg)}} .t{font-size:16px;font-weight:700;color:#38bdf8;}"
            + ".s{font-size:13px;color:#94a3b8;margin-top:6px;}</style></head>"
            + "<body><div class='spin'></div><div class='t'>⚡ Đang khởi động Free AI Agent (Port 5050)...</div>"
            + "</body></html>";

    private final MainActivity activity;
    private final FrameLayout rootLayout;
    private final WebViewHost primaryHost;
    private final Handler mainHandler = new Handler(Looper.getMainLooper());

    private WebView freeWebView;
    private TextView switchButton;
    private TextView termButton;
    private boolean freeModeActive = false;
    private boolean destroyed = false;
    private boolean serverLoaded = false;
    private String pendingSessionId = null;

    public FreeAgentHost(MainActivity activity, FrameLayout rootLayout, WebViewHost primaryHost) {
        this.activity = activity;
        this.rootLayout = rootLayout;
        this.primaryHost = primaryHost;
        createSwitcherButton();
        createTerminalButton();
    }

    private int dp(int v) {
        float d = activity.getResources().getDisplayMetrics().density;
        return Math.round(v * d);
    }

    @SuppressLint("ClickableViewAccessibility")
    private void createSwitcherButton() {
        switchButton = new TextView(activity);
        switchButton.setText("⚡ Free");
        switchButton.setTextColor(Color.WHITE);
        switchButton.setTextSize(12f);
        switchButton.setTypeface(Typeface.DEFAULT_BOLD);
        switchButton.setGravity(Gravity.CENTER);
        switchButton.setPadding(dp(12), dp(7), dp(12), dp(7));
        if (Build.VERSION.SDK_INT >= 21) {
            switchButton.setElevation(dp(8));
        }
        applyButtonStyle(false);

        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT
        );
        lp.gravity = Gravity.TOP | Gravity.START;

        DisplayMetrics dm = activity.getResources().getDisplayMetrics();
        SharedPreferences prefs = activity.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
        float defaultX = Math.max(dp(8), dm.widthPixels - dp(86));
        float defaultY = Math.round(dm.heightPixels * 0.42f);
        float savedX = prefs.getFloat(KEY_BTN_X, defaultX);
        float savedY = prefs.getFloat(KEY_BTN_Y, defaultY);
        switchButton.setX(Math.max(0, Math.min(savedX, dm.widthPixels - dp(64))));
        switchButton.setY(Math.max(dp(36), Math.min(savedY, dm.heightPixels - dp(96))));
        switchButton.setVisibility(View.GONE);

        final float touchSlop = dp(8);
        final float[] downRaw = new float[2];
        final float[] startPos = new float[2];
        final boolean[] dragging = new boolean[1];
        final boolean[] longPressTriggered = new boolean[1];
        final Runnable longPressTask = new Runnable() {
            @Override
            public void run() {
                if (!dragging[0]) {
                    longPressTriggered[0] = true;
                    if (freeModeActive && freeWebView != null) {
                        Toast.makeText(activity, "Đang tải lại Free AI Agent...", Toast.LENGTH_SHORT).show();
                        ensureServerAndLoad(true);
                    } else {
                        toggleMode();
                    }
                }
            }
        };

        switchButton.setOnTouchListener(new View.OnTouchListener() {
            @Override
            public boolean onTouch(View v, MotionEvent e) {
                switch (e.getActionMasked()) {
                    case MotionEvent.ACTION_DOWN:
                        downRaw[0] = e.getRawX();
                        downRaw[1] = e.getRawY();
                        startPos[0] = v.getX();
                        startPos[1] = v.getY();
                        dragging[0] = false;
                        longPressTriggered[0] = false;
                        mainHandler.postDelayed(longPressTask, 650);
                        return true;
                    case MotionEvent.ACTION_MOVE:
                        float dx = e.getRawX() - downRaw[0];
                        float dy = e.getRawY() - downRaw[1];
                        if (!dragging[0] && (Math.abs(dx) > touchSlop || Math.abs(dy) > touchSlop)) {
                            dragging[0] = true;
                            mainHandler.removeCallbacks(longPressTask);
                        }
                        if (dragging[0]) {
                            int maxW = Math.max(1, rootLayout.getWidth() - v.getWidth());
                            int maxH = Math.max(1, rootLayout.getHeight() - v.getHeight());
                            float nx = Math.max(0, Math.min(startPos[0] + dx, maxW));
                            float ny = Math.max(dp(24), Math.min(startPos[1] + dy, maxH - dp(16)));
                            v.setX(nx);
                            v.setY(ny);
                        }
                        return true;
                    case MotionEvent.ACTION_UP:
                    case MotionEvent.ACTION_CANCEL:
                        mainHandler.removeCallbacks(longPressTask);
                        if (dragging[0]) {
                            prefs.edit()
                                    .putFloat(KEY_BTN_X, v.getX())
                                    .putFloat(KEY_BTN_Y, v.getY())
                                    .apply();
                        } else if (!longPressTriggered[0] && e.getActionMasked() == MotionEvent.ACTION_UP) {
                            if (freeModeActive) {
                                toggleMode();
                            } else {
                                com.agy.ui.ModelGatewayDialog.show(activity, () -> applyButtonStyle(false));
                            }
                        }
                        return true;
                }
                return false;
            }
        });

        rootLayout.addView(switchButton, lp);
    }

    @SuppressLint("ClickableViewAccessibility")
    private void createTerminalButton() {
        termButton = new TextView(activity);
        termButton.setText(">_");
        termButton.setTextColor(Color.WHITE);
        termButton.setTextSize(13f);
        termButton.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
        termButton.setGravity(Gravity.CENTER);
        termButton.setPadding(dp(11), dp(7), dp(11), dp(7));
        if (Build.VERSION.SDK_INT >= 21) {
            termButton.setElevation(dp(8));
        }
        GradientDrawable bg = new GradientDrawable();
        bg.setCornerRadius(dp(18));
        bg.setColor(0xE6111827);
        bg.setStroke(dp(1), 0xFF34D399);
        termButton.setBackground(bg);

        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT
        );
        lp.gravity = Gravity.TOP | Gravity.START;

        DisplayMetrics dm = activity.getResources().getDisplayMetrics();
        final SharedPreferences prefs = activity.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
        float defaultX = Math.max(dp(8), dm.widthPixels - dp(76));
        float defaultY = Math.round(dm.heightPixels * 0.42f) + dp(48);
        float savedX = prefs.getFloat("term_btn_x", defaultX);
        float savedY = prefs.getFloat("term_btn_y", defaultY);
        termButton.setX(Math.max(0, Math.min(savedX, dm.widthPixels - dp(56))));
        termButton.setY(Math.max(dp(36), Math.min(savedY, dm.heightPixels - dp(96))));
        termButton.setVisibility(View.GONE);

        final float touchSlop = dp(8);
        final float[] downRaw = new float[2];
        final float[] startPos = new float[2];
        final boolean[] dragging = new boolean[1];
        termButton.setOnTouchListener(new View.OnTouchListener() {
            @Override
            public boolean onTouch(View v, MotionEvent e) {
                switch (e.getActionMasked()) {
                    case MotionEvent.ACTION_DOWN:
                        downRaw[0] = e.getRawX();
                        downRaw[1] = e.getRawY();
                        startPos[0] = v.getX();
                        startPos[1] = v.getY();
                        dragging[0] = false;
                        return true;
                    case MotionEvent.ACTION_MOVE:
                        float dx = e.getRawX() - downRaw[0];
                        float dy = e.getRawY() - downRaw[1];
                        if (!dragging[0] && (Math.abs(dx) > touchSlop || Math.abs(dy) > touchSlop)) {
                            dragging[0] = true;
                        }
                        if (dragging[0]) {
                            int maxW = Math.max(1, rootLayout.getWidth() - v.getWidth());
                            int maxH = Math.max(1, rootLayout.getHeight() - v.getHeight());
                            v.setX(Math.max(0, Math.min(startPos[0] + dx, maxW)));
                            v.setY(Math.max(dp(24), Math.min(startPos[1] + dy, maxH - dp(16))));
                        }
                        return true;
                    case MotionEvent.ACTION_UP:
                    case MotionEvent.ACTION_CANCEL:
                        if (dragging[0]) {
                            prefs.edit().putFloat("term_btn_x", v.getX()).putFloat("term_btn_y", v.getY()).apply();
                        } else if (e.getActionMasked() == MotionEvent.ACTION_UP) {
                            openAntigravityTerminal();
                        }
                        return true;
                }
                return false;
            }
        });
        rootLayout.addView(termButton, lp);
    }

    /** Switch to Antigravity and send Ctrl+J (toggleBottomPane = Toggle Terminal) to its web UI. */
    private void openAntigravityTerminal() {
        if (destroyed) {
            return;
        }
        if (freeModeActive) {
            showPrimaryMode();
        }
        if (primaryHost == null || primaryHost.getWebView() == null) {
            return;
        }
        final WebView wv = primaryHost.getWebView();
        String js = "(function(){"
                + "function vis(){var x=document.querySelector('.xterm-helper-textarea');return !!(x&&x.offsetParent!==null);}"
                + "if(vis()){document.querySelector('.xterm-helper-textarea').focus();return 'focus';}"
                + "function fire(k,c,kc){var o={key:k,code:c,keyCode:kc,which:kc,ctrlKey:true,bubbles:true,cancelable:true};"
                + "var t=document.activeElement||document.body;"
                + "['keydown','keyup'].forEach(function(n){var ev=new KeyboardEvent(n,o);t.dispatchEvent(ev);});}"
                + "fire('j','KeyJ',74);"
                + "return 'sent';})();";
        wv.evaluateJavascript(js, null);
        mainHandler.postDelayed(new Runnable() {
            @Override
            public void run() {
                if (destroyed) {
                    return;
                }
                wv.evaluateJavascript("(function(){var x=document.querySelector('.xterm-helper-textarea');"
                        + "if(x&&x.offsetParent!==null){x.focus();return 'ok';}return 'none';})();",
                        new ValueCallback<String>() {
                            @Override
                            public void onReceiveValue(String v) {
                                if (v != null && v.contains("none")) {
                                    Toast.makeText(activity, "Hãy mở 1 cuộc trò chuyện Antigravity rồi bấm >_ lại", Toast.LENGTH_SHORT).show();
                                }
                            }
                        });
            }
        }, 700);
    }

    private void applyButtonStyle(boolean inFreeMode) {
        GradientDrawable bg = new GradientDrawable();
        bg.setCornerRadius(dp(18));
        if (inFreeMode) {
            bg.setColor(0xE64C1D95); // Deep purple translucent
            bg.setStroke(dp(1), 0xFFC084FC);
            switchButton.setText("✦ AGY");
        } else if (new com.agy.core.ModelGateway(activity).enabled()) {
            bg.setColor(0xE678350F); // Deep amber translucent when External AI Gateway is active
            bg.setStroke(dp(1), 0xFFF59E0B);
            switchButton.setText("⚡ API ON");
        } else {
            bg.setColor(0xE60C4A6E); // Deep sky translucent
            bg.setStroke(dp(1), 0xFF38BDF8);
            switchButton.setText("⚡ API");
        }
        switchButton.setBackground(bg);
    }

    /** Reveal the floating switcher button once splash is dismissed. */
    public void showSwitcherButton() {
        if (switchButton != null && !destroyed) {
            applyButtonStyle(freeModeActive);
            switchButton.setVisibility(View.VISIBLE);
            if (termButton != null) { termButton.setVisibility(View.VISIBLE); }
            switchButton.bringToFront();
            if (termButton != null) { termButton.bringToFront(); }
        }
    }

    public boolean isFreeModeActive() {
        return freeModeActive;
    }

    public void toggleMode() {
        if (freeModeActive) {
            showPrimaryMode();
        } else {
            showFreeMode();
        }
    }

    public void showPrimaryMode() {
        freeModeActive = false;
        if (freeWebView != null) {
            freeWebView.setVisibility(View.GONE);
        }
        if (primaryHost != null && primaryHost.getWebView() != null) {
            primaryHost.getWebView().setVisibility(View.VISIBLE);
        }
        applyButtonStyle(false);
        if (switchButton != null) {
            switchButton.bringToFront();
            if (termButton != null) { termButton.bringToFront(); }
        }
    }

    public void showFreeModeWithSession(String sessionId) {
        if (sessionId != null && !sessionId.isEmpty() && !"latest".equals(sessionId)) {
            this.pendingSessionId = sessionId;
        }
        showFreeMode();
        if (serverLoaded && freeWebView != null) {
            dispatchPendingSession();
        }
    }

    private void dispatchPendingSession() {
        final String sid = this.pendingSessionId;
        if (sid == null || sid.isEmpty() || freeWebView == null) {
            return;
        }
        this.pendingSessionId = null;
        mainHandler.postDelayed(new Runnable() {
            @Override
            public void run() {
                if (!destroyed && freeWebView != null) {
                    String js = "window.switchSession && window.switchSession(" + org.json.JSONObject.quote(sid) + ");";
                    freeWebView.evaluateJavascript(js, null);
                }
            }
        }, 350);
    }

    public void showFreeMode() {
        freeModeActive = true;
        ensureFreeWebView();
        if (primaryHost != null && primaryHost.getWebView() != null) {
            primaryHost.getWebView().setVisibility(View.INVISIBLE);
        }
        freeWebView.setVisibility(View.VISIBLE);
        applyButtonStyle(true);
        if (switchButton != null) {
            switchButton.bringToFront();
            if (termButton != null) { termButton.bringToFront(); }
        }
        ensureServerAndLoad(false);
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void ensureFreeWebView() {
        if (freeWebView != null) {
            return;
        }
        freeWebView = new WebView(activity);
        freeWebView.setBackgroundColor(0xFF0B0E17);
        WebSettings s = freeWebView.getSettings();
        s.setJavaScriptEnabled(true);
        freeWebView.addJavascriptInterface(new FreeBridge(), "AgyHost");
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setAllowFileAccess(true);
        s.setAllowContentAccess(true);
        s.setJavaScriptCanOpenWindowsAutomatically(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        if (Build.VERSION.SDK_INT >= 21) {
            s.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        }
        freeWebView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                if (url != null && (url.startsWith("http://127.0.0.1") || url.startsWith("http://localhost"))) {
                    return false;
                }
                return super.shouldOverrideUrlLoading(view, url);
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                super.onPageFinished(view, url);
                if (url != null && url.startsWith(BASE_URL)) {
                    dispatchPendingSession();
                }
            }
        });
        freeWebView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView webView,
                                             ValueCallback<Uri[]> filePathCallback,
                                             FileChooserParams fileChooserParams) {
                return activity.onShowFileChooser(webView, filePathCallback, fileChooserParams);
            }
        });

        int idx = rootLayout.indexOfChild(switchButton);
        if (idx >= 0) {
            rootLayout.addView(freeWebView, idx, ViewParams.full());
        } else {
            rootLayout.addView(freeWebView, ViewParams.full());
        }
    }

    private void ensureServerAndLoad(final boolean forceReload) {
        if (serverLoaded && !forceReload) {
            return;
        }
        if (freeWebView != null && !serverLoaded) {
            freeWebView.loadDataWithBaseURL(BASE_URL, LOADING_HTML, "text/html", "UTF-8", null);
        }
        new Thread(new Runnable() {
            @Override
            public void run() {
                seedBuiltInAgentIfNeeded(false);
                boolean ready = isServerAlive();
                if (!ready) {
                    startPythonServer();
                    for (int i = 0; i < 20; i++) {
                        try {
                            Thread.sleep(250);
                        } catch (InterruptedException ignored) {
                            break;
                        }
                        if (isServerAlive()) {
                            ready = true;
                            break;
                        }
                    }
                }
                if (!ready) {
                    Log.w(TAG, "Free AI failed to boot on port " + PORT + " -> auto self-heal from APK factory seed");
                    seedBuiltInAgentIfNeeded(true);
                    startPythonServer();
                    for (int i = 0; i < 20; i++) {
                        try {
                            Thread.sleep(250);
                        } catch (InterruptedException ignored) {
                            break;
                        }
                        if (isServerAlive()) {
                            ready = true;
                            break;
                        }
                    }
                }
                final boolean ok = ready;
                mainHandler.post(new Runnable() {
                    @Override
                    public void run() {
                        if (destroyed || freeWebView == null) {
                            return;
                        }
                        if (ok) {
                            serverLoaded = true;
                            freeWebView.loadUrl(BASE_URL);
                        } else {
                            String errHtml = "<!doctype html><html><body style='background:#0b0e17;color:#f87171;"
                                    + "font-family:sans-serif;padding:28px;text-align:center;'>"
                                    + "<h3>Không khởi động được Free AI Agent</h3>"
                                    + "<p style='color:#94a3b8;font-size:14px;'>Chạy lệnh <code>free-ai-restore</code> trong Terminal Antigravity "
                                    + "(hoặc <code>pkg install python</code>), sau đó nhấn giữ nút ✦ AGY để thử lại.</p>"
                                    + "</body></html>";
                            freeWebView.loadDataWithBaseURL(BASE_URL, errHtml, "text/html", "UTF-8", null);
                        }
                    }
                });
            }
        }, "agy-free-agent-boot").start();
    }

    private boolean isServerAlive() {
        HttpURLConnection conn = null;
        try {
            conn = (HttpURLConnection) new URL(HEALTH_URL).openConnection();
            conn.setConnectTimeout(450);
            conn.setReadTimeout(600);
            conn.setRequestMethod("GET");
            int code = conn.getResponseCode();
            return code >= 200 && code < 500;
        } catch (Exception e) {
            return false;
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
    }

    private String getApkUpdateStamp() {
        try {
            android.content.pm.PackageInfo pi = activity.getPackageManager()
                    .getPackageInfo(activity.getPackageName(), 0);
            return pi.versionCode + "_" + pi.lastUpdateTime;
        } catch (Throwable t) {
            return "";
        }
    }

    private void seedBuiltInAgentIfNeeded(boolean forceOverwrite) {
        try {
            File filesDir = activity.getFilesDir();
            File seedDir = new File(filesDir, "usr/share/agy-free-agent");
            File targetDir = new File(filesDir, ".gemini/config/AIAgent");
            if (!seedDir.isDirectory()) {
                return;
            }
            if (!targetDir.exists()) {
                targetDir.mkdirs();
            }
            File stampFile = new File(targetDir, ".apk_seed_stamp");
            String currentStamp = getApkUpdateStamp();
            boolean apkReinstalled = false;
            if (!currentStamp.isEmpty()) {
                String savedStamp = "";
                if (stampFile.isFile()) {
                    try {
                        java.io.BufferedReader br = new java.io.BufferedReader(new java.io.FileReader(stampFile));
                        String line = br.readLine();
                        br.close();
                        if (line != null) savedStamp = line.trim();
                    } catch (Exception ignored) {}
                }
                if (!currentStamp.equals(savedStamp)) {
                    apkReinstalled = true;
                }
            }
            boolean shouldOverwrite = forceOverwrite || apkReinstalled;
            copySeedTree(seedDir, targetDir, shouldOverwrite);
            if (!currentStamp.isEmpty() && shouldOverwrite) {
                try {
                    java.io.FileWriter fw = new java.io.FileWriter(stampFile, false);
                    fw.write(currentStamp);
                    fw.close();
                } catch (Exception ignored) {}
            }
        } catch (Throwable t) {
            Log.w(TAG, "seedBuiltInAgentIfNeeded error: " + t.getMessage());
        }
    }

    private static void copySeedTree(File srcDir, File dstDir, boolean overwrite) {
        File[] files = srcDir.listFiles();
        if (files == null) {
            return;
        }
        if (!dstDir.exists()) {
            dstDir.mkdirs();
        }
        for (File src : files) {
            File dst = new File(dstDir, src.getName());
            if (src.isDirectory()) {
                copySeedTree(src, dst, overwrite);
            } else if (src.isFile()) {
                if (overwrite || !dst.exists()) {
                    copyFile(src, dst);
                }
            }
        }
    }

    private static void copyFile(File src, File dst) {
        InputStream in = null;
        OutputStream out = null;
        try {
            in = new FileInputStream(src);
            out = new FileOutputStream(dst);
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) > 0) {
                out.write(buf, 0, n);
            }
        } catch (Exception ignored) {
        } finally {
            try { if (in != null) in.close(); } catch (Exception ignored) {}
            try { if (out != null) out.close(); } catch (Exception ignored) {}
        }
    }

    private void startPythonServer() {
        try {
            File filesDir = activity.getFilesDir();
            File prefixDir = new File(filesDir, "usr");
            File pyBin = new File(prefixDir, "bin/python3");
            if (!pyBin.exists()) {
                pyBin = new File(prefixDir, "bin/python");
            }
            File aiDir = new File(filesDir, ".gemini/config/AIAgent");
            File webScript = new File(aiDir, "web_agent.py");
            if (!pyBin.exists() || !webScript.exists()) {
                Log.w(TAG, "Missing python or web_agent.py: py=" + pyBin.exists() + " web=" + webScript.exists());
                return;
            }
            ProcessBuilder pb = new ProcessBuilder(pyBin.getAbsolutePath(), webScript.getAbsolutePath(), "--daemon");
            pb.directory(aiDir);
            Map<String, String> env = pb.environment();
            File runtimeBin = new File(filesDir, "runtime/bin");
            File tlsDir = new File(prefixDir, "etc/tls");
            env.put("HOME", filesDir.getAbsolutePath());
            env.put("PREFIX", prefixDir.getAbsolutePath());
            env.put("PATH", new File(prefixDir, "bin").getAbsolutePath() + ":" + runtimeBin.getAbsolutePath() + ":/system/bin:/system/xbin");
            env.put("LD_LIBRARY_PATH", new File(prefixDir, "lib").getAbsolutePath());
            env.put("TMPDIR", new File(prefixDir, "tmp").getAbsolutePath());
            env.put("SSL_CERT_FILE", new File(tlsDir, "cert.pem").getAbsolutePath());
            env.put("CURL_CA_BUNDLE", new File(tlsDir, "cert.pem").getAbsolutePath());
            env.put("OPENSSL_CONF", new File(tlsDir, "openssl.cnf").getAbsolutePath());
            env.put("GIT_CONFIG_NOSYSTEM", "1");
            env.put("GIT_ATTR_NOSYSTEM", "1");
            env.put("PAGER", "cat");
            env.put("AGY_FREE_PORT", String.valueOf(PORT));
            env.put("AGY_AI_AGENT_DIR", aiDir.getAbsolutePath());
            pb.redirectErrorStream(true);
            pb.start();
        } catch (Throwable t) {
            Log.e(TAG, "startPythonServer failed: " + t.getMessage(), t);
        }
    }

    public boolean handleBack() {
        if (!freeModeActive) {
            return false;
        }
        if (freeWebView != null && freeWebView.canGoBack()) {
            freeWebView.goBack();
            return true;
        }
        showPrimaryMode();
        return true;
    }

    public void onPause() {
        if (freeWebView != null) {
            freeWebView.onPause();
        }
    }

    public void onResume() {
        if (freeWebView != null) {
            freeWebView.onResume();
        }
    }

    public void destroy() {
        destroyed = true;
        mainHandler.removeCallbacksAndMessages(null);
        if (freeWebView != null) {
            try {
                freeWebView.stopLoading();
                freeWebView.setWebChromeClient(null);
                freeWebView.setWebViewClient(null);
                freeWebView.destroy();
            } catch (Exception ignored) {
            }
            freeWebView = null;
        }
    }

    private final class FreeBridge {
        @android.webkit.JavascriptInterface
        public void openFullTerminal() {
            mainHandler.post(new Runnable() {
                @Override
                public void run() {
                    if (destroyed) {
                        return;
                    }
                    showPrimaryMode();
                    if (primaryHost != null && primaryHost.getWebView() != null) {
                        String js = "(function(){"
                                + "var xt=document.querySelector('.xterm-helper-textarea');"
                                + "if(xt && xt.offsetParent!==null){xt.focus();return;}"
                                + "var ev=new KeyboardEvent('keydown',{key:'`',code:'Backquote',keyCode:192,which:192,ctrlKey:true,bubbles:true,cancelable:true});"
                                + "document.dispatchEvent(ev);window.dispatchEvent(ev);"
                                + "setTimeout(function(){var t=document.querySelector('.xterm-helper-textarea');if(t)t.focus();},250);"
                                + "})();";
                        primaryHost.getWebView().evaluateJavascript(js, null);
                    }
                }
            });
        }
    }

}
