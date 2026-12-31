package com.agy.core;

import android.content.Context;
import android.util.Log;

import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.TimeUnit;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/**
 * Manages the local vahapogut/antigravity-add-model loopback proxy (127.0.0.1:50999)
 * so liblanguage_server.so can use CLOUD_CODE_URL to display BOTH native Google
 * models AND external API providers (Gemini Native, OpenAI, Anthropic, Groq,
 * OpenRouter, DeepSeek, Ollama) together in the native bottom model picker,
 * along with Google Account Pools, Quota tracking, and Fallback chains.
 */
public final class CustomProviderProxy {

    private static final String TAG = "CustomProviderProxy";
    private static final String ASSET_ZIP = "custom-providers.zip";
    private static final String BUNDLE_VERSION = "vahapogut-2.3.0-agy1";
    public static final int PORT = 50999;
    public static final String ENDPOINT = "http://127.0.0.1:" + PORT;

    private CustomProviderProxy() {}

    public static File getInstallDir(Context context) {
        return new File(context.getApplicationContext().getFilesDir(), ".gemini/custom-providers");
    }

    public static File getScriptFile(Context context) {
        return new File(getInstallDir(context), "scripts/desktop-service.mjs");
    }

    public static File getNodeBin(Context context) {
        File files = context.getApplicationContext().getFilesDir();
        File wrapper = new File(files, "runtime/bin/node");
        if (wrapper.isFile() && wrapper.canExecute()) return wrapper;
        return new File(files, "usr/bin/node");
    }

    public static boolean isInstalled(Context context) {
        ensureBundleExtracted(context);
        return getScriptFile(context).isFile() && getNodeBin(context).canExecute();
    }

    private static String readSmallText(File f) {
        if (!f.isFile() || f.length() > 256) return "";
        try (FileInputStream fis = new FileInputStream(f)) {
            byte[] buf = new byte[(int) f.length()];
            int n = fis.read(buf);
            return n > 0 ? new String(buf, 0, n, StandardCharsets.UTF_8).trim() : "";
        } catch (Exception ignored) {
            return "";
        }
    }

    private static void deleteRecursive(File f) {
        if (f == null || !f.exists()) return;
        File[] children = f.listFiles();
        if (children != null) {
            for (File c : children) deleteRecursive(c);
        }
        f.delete();
    }

    /**
     * Ensures the bundled vahapogut/antigravity-add-model v2.3.0 runtime is extracted
     * into ~/.gemini/custom-providers/. Automatically upgrades older installs (e.g.
     * LandmineHQ v2.0.7) while keeping user data in ~/.gemini/antigravity/ intact.
     */
    public static synchronized void ensureBundleExtracted(Context context) {
        Context app = context.getApplicationContext();
        File installDir = getInstallDir(app);
        File marker = new File(installDir, ".bundle-version");
        if (BUNDLE_VERSION.equals(readSmallText(marker)) && getScriptFile(app).isFile()) {
            return;
        }
        try (InputStream raw = app.getAssets().open(ASSET_ZIP)) {
            Log.i(TAG, "Extracting bundled " + BUNDLE_VERSION + " -> " + installDir.getAbsolutePath());
            if (isRunning() && getScriptFile(app).isFile() && getNodeBin(app).canExecute()) {
                stopSync(app);
            }
            File staging = new File(installDir.getParentFile(), "custom-providers.staging");
            deleteRecursive(staging);
            staging.mkdirs();
            String stagingCanon = staging.getCanonicalPath() + File.separator;
            byte[] buf = new byte[16384];
            try (ZipInputStream zis = new ZipInputStream(new BufferedInputStream(raw))) {
                ZipEntry entry;
                while ((entry = zis.getNextEntry()) != null) {
                    File out = new File(staging, entry.getName());
                    if (!out.getCanonicalPath().startsWith(stagingCanon)) {
                        throw new SecurityException("Blocked zip entry outside target: " + entry.getName());
                    }
                    if (entry.isDirectory()) {
                        out.mkdirs();
                    } else {
                        File parent = out.getParentFile();
                        if (parent != null && !parent.exists()) parent.mkdirs();
                        try (FileOutputStream fos = new FileOutputStream(out)) {
                            int len;
                            while ((len = zis.read(buf)) > 0) fos.write(buf, 0, len);
                        }
                    }
                    zis.closeEntry();
                }
            }
            deleteRecursive(installDir);
            if (!staging.renameTo(installDir)) {
                Log.w(TAG, "Rename staging failed; copying fallback not needed if parent exists");
            }
            Log.i(TAG, "Extracted bundled " + BUNDLE_VERSION + " successfully.");
        } catch (Exception e) {
            Log.w(TAG, "Bundle extract skipped or failed: " + e.getMessage());
        }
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

    private static void stopSync(Context context) {
        try {
            File node = getNodeBin(context);
            File script = getScriptFile(context);
            ProcessBuilder pb = new ProcessBuilder(
                    node.getAbsolutePath(), script.getAbsolutePath(), "stop");
            pb.directory(script.getParentFile().getParentFile());
            applyNodeEnv(context, pb);
            Process p = pb.start();
            p.waitFor(2500, TimeUnit.MILLISECONDS);
        } catch (Exception e) {
            Log.w(TAG, "stopSync ignored: " + e.getMessage());
        }
    }

    /**
     * Ensures the loopback proxy is running before language_server launches.
     * Returns immediately if already listening; otherwise starts it and waits up to waitMs.
     */
    public static boolean ensureStartedSync(Context context, long waitMs) {
        ensureBundleExtracted(context);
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
        if (!getScriptFile(context).isFile()) return;
        new Thread(() -> stopSync(context), "CustomProviderProxyStop").start();
    }

    /** Returns the authenticated local Model Manager URL, or null if unavailable. */
    public static String getManagementUrl(Context context) {
        try {
            JSONObject obj = readStateJson(context);
            if (obj == null) return null;
            int port = obj.optInt("port", PORT);
            String token = obj.optString("token", "").trim();
            if (token.isEmpty()) return null;
            return "http://127.0.0.1:" + port + "/_addon/#token=" + token;
        } catch (Exception e) {
            Log.w(TAG, "Cannot read proxy state.json: " + e.getMessage());
            return null;
        }
    }

    private static JSONObject readStateJson(Context context) {
        try {
            File stateFile = new File(context.getApplicationContext().getFilesDir(),
                    ".gemini/antigravity/.ide-proxy/state.json");
            if (!stateFile.isFile() || stateFile.length() > 16384) return null;
            byte[] buf = new byte[(int) stateFile.length()];
            try (FileInputStream fis = new FileInputStream(stateFile)) {
                int n = fis.read(buf);
                if (n <= 0) return null;
                return new JSONObject(new String(buf, 0, n, StandardCharsets.UTF_8));
            }
        } catch (Exception ignored) {
            return null;
        }
    }

    /** Calls /_addon/rpc on the local vahapogut proxy and returns JSON {"ok":true,"data":...} or {"ok":false,"error":...}. */
    public static String invokeRpcSync(Context context, String channel, String argsJson) {
        try {
            if (!isRunning()) {
                ensureStartedSync(context, 4500);
            }
            JSONObject state = readStateJson(context);
            if (state == null) {
                return "{\"ok\":false,\"error\":\"Local Model Manager proxy is not running\"}";
            }
            int port = state.optInt("port", PORT);
            String token = state.optString("token", "").trim();
            if (token.isEmpty()) {
                return "{\"ok\":false,\"error\":\"Missing proxy auth token\"}";
            }
            JSONObject reqObj = new JSONObject();
            reqObj.put("channel", channel);
            reqObj.put("args", new org.json.JSONArray(argsJson != null && !argsJson.isEmpty() ? argsJson : "[]"));
            byte[] bodyBytes = reqObj.toString().getBytes(StandardCharsets.UTF_8);

            java.net.URL url = new java.net.URL("http://127.0.0.1:" + port + "/_addon/rpc");
            java.net.HttpURLConnection conn = (java.net.HttpURLConnection) url.openConnection();
            conn.setRequestMethod("POST");
            conn.setConnectTimeout(4000);
            conn.setReadTimeout(30000);
            conn.setDoOutput(true);
            conn.setRequestProperty("Content-Type", "application/json");
            conn.setRequestProperty("Authorization", "Bearer " + token);
            conn.setFixedLengthStreamingMode(bodyBytes.length);
            try (java.io.OutputStream os = conn.getOutputStream()) {
                os.write(bodyBytes);
            }
            int code = conn.getResponseCode();
            InputStream stream = (code >= 200 && code < 300) ? conn.getInputStream() : conn.getErrorStream();
            java.io.ByteArrayOutputStream baos = new java.io.ByteArrayOutputStream();
            if (stream != null) {
                byte[] buf = new byte[8192];
                int len;
                while ((len = stream.read(buf)) > 0) baos.write(buf, 0, len);
                stream.close();
            }
            String respText = baos.toString("UTF-8");
            conn.disconnect();
            if (code >= 200 && code < 300) {
                return "{\"ok\":true,\"data\":" + (respText.isEmpty() ? "null" : respText) + "}";
            }
            String errMsg = "HTTP " + code;
            try {
                JSONObject errObj = new JSONObject(respText);
                if (errObj.has("error")) errMsg = errObj.optString("error", errMsg);
            } catch (Exception ignored) {}
            JSONObject out = new JSONObject();
            out.put("ok", false);
            out.put("error", errMsg);
            return out.toString();
        } catch (Exception e) {
            try {
                JSONObject out = new JSONObject();
                out.put("ok", false);
                out.put("error", e.getMessage() != null ? e.getMessage() : "RPC error");
                return out.toString();
            } catch (Exception ignored) {
                return "{\"ok\":false,\"error\":\"RPC error\"}";
            }
        }
    }
}
