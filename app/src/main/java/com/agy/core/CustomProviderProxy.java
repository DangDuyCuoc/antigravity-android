package com.agy.core;

import android.content.Context;
import android.util.Log;

import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.TimeUnit;

/**
 * Manages the local LandmineHQ Custom Providers loopback proxy (127.0.0.1:50999)
 * so liblanguage_server.so can use CLOUD_CODE_URL to display BOTH native Google
 * models AND external API providers (Gemini Native, OpenAI, Anthropic, Groq,
 * OpenRouter, DeepSeek, Ollama) together in the native bottom model picker.
 */
public final class CustomProviderProxy {

    private static final String TAG = "CustomProviderProxy";
    public static final int PORT = 50999;
    public static final String ENDPOINT = "http://127.0.0.1:" + PORT;

    private CustomProviderProxy() {}

    public static File getScriptFile(Context context) {
        return new File(context.getApplicationContext().getFilesDir(),
                ".gemini/custom-providers/scripts/desktop-service.mjs");
    }

    public static File getNodeBin(Context context) {
        File files = context.getApplicationContext().getFilesDir();
        File wrapper = new File(files, "runtime/bin/node");
        if (wrapper.isFile() && wrapper.canExecute()) return wrapper;
        return new File(files, "usr/bin/node");
    }

    public static boolean isInstalled(Context context) {
        return getScriptFile(context).isFile() && getNodeBin(context).canExecute();
    }

    public static boolean isRunning() {
        try (Socket s = new Socket()) {
            s.connect(new InetSocketAddress("127.0.0.1", PORT), 250);
            return true;
        } catch (Exception ignored) {
            return false;
        }
    }

    private static void applyNodeEnv(Context context, ProcessBuilder pb) {
        File files = context.getApplicationContext().getFilesDir();
        File prefix = new File(files, "usr");
        pb.environment().put("HOME", files.getAbsolutePath());
        pb.environment().put("PREFIX", prefix.getAbsolutePath());
        pb.environment().put("LD_LIBRARY_PATH", new File(prefix, "lib").getAbsolutePath());
        pb.environment().put("PATH", new File(prefix, "bin").getAbsolutePath() + ":/system/bin");
        pb.environment().put("OPENSSL_CONF", new File(prefix, "etc/tls/openssl.cnf").getAbsolutePath());
        pb.environment().put("SSL_CERT_FILE", new File(prefix, "etc/tls/cert.pem").getAbsolutePath());
        pb.environment().put("CURL_CA_BUNDLE", new File(prefix, "etc/tls/cert.pem").getAbsolutePath());
        pb.environment().remove("LD_PRELOAD");
    }

    /**
     * Ensures the loopback proxy is running before language_server launches.
     * Returns immediately if already listening; otherwise starts it and waits up to waitMs.
     */
    public static boolean ensureStartedSync(Context context, long waitMs) {
        if (isRunning()) return true;
        if (!isInstalled(context)) {
            Log.i(TAG, "Custom provider proxy not installed; skipping.");
            return false;
        }
        try {
            File files = context.getApplicationContext().getFilesDir();
            // Clear stale start.lock if proxy is not listening
            File staleLock = new File(files, ".gemini/antigravity/.ide-proxy/start.lock");
            if (staleLock.isFile()) {
                staleLock.delete();
            }
            File node = getNodeBin(context);
            File script = getScriptFile(context);
            ProcessBuilder pb = new ProcessBuilder(
                    node.getAbsolutePath(),
                    script.getAbsolutePath(),
                    "start",
                    "--port", String.valueOf(PORT)
            );
            pb.directory(script.getParentFile().getParentFile());
            applyNodeEnv(context, pb);
            Process p = pb.start();
            p.waitFor(Math.max(2500L, waitMs), TimeUnit.MILLISECONDS);
        } catch (Exception e) {
            Log.w(TAG, "Failed to start custom provider proxy: " + e.getMessage());
        }
        long deadline = System.currentTimeMillis() + Math.min(3000L, waitMs);
        while (System.currentTimeMillis() < deadline) {
            if (isRunning()) {
                Log.i(TAG, "Custom provider loopback proxy ready at " + ENDPOINT);
                return true;
            }
            try { Thread.sleep(150); } catch (InterruptedException ignored) { break; }
        }
        return isRunning();
    }

    public static void stopAsync(Context context) {
        if (!isInstalled(context)) return;
        new Thread(() -> {
            try {
                File node = getNodeBin(context);
                File script = getScriptFile(context);
                ProcessBuilder pb = new ProcessBuilder(
                        node.getAbsolutePath(), script.getAbsolutePath(), "stop");
                pb.directory(script.getParentFile().getParentFile());
                applyNodeEnv(context, pb);
                Process p = pb.start();
                p.waitFor(2000, TimeUnit.MILLISECONDS);
            } catch (Exception e) {
                Log.w(TAG, "Failed to stop custom provider proxy: " + e.getMessage());
            }
        }, "CustomProviderProxyStop").start();
    }

    /** Returns the authenticated local Model Manager URL, or null if unavailable. */
    public static String getManagementUrl(Context context) {
        try {
            File stateFile = new File(context.getApplicationContext().getFilesDir(),
                    ".gemini/antigravity/.ide-proxy/state.json");
            if (!stateFile.isFile() || stateFile.length() > 16384) return null;
            byte[] buf = new byte[(int) stateFile.length()];
            try (FileInputStream fis = new FileInputStream(stateFile)) {
                int n = fis.read(buf);
                if (n <= 0) return null;
                JSONObject obj = new JSONObject(new String(buf, 0, n, StandardCharsets.UTF_8));
                int port = obj.optInt("port", PORT);
                String token = obj.optString("token", "").trim();
                if (token.isEmpty()) return null;
                return "http://127.0.0.1:" + port + "/_addon/#token=" + token;
            }
        } catch (Exception e) {
            Log.w(TAG, "Cannot read proxy state.json: " + e.getMessage());
            return null;
        }
    }
}
