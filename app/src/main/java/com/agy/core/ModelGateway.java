package com.agy.core;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Handler;
import android.os.Looper;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import android.util.Log;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyStore;
import java.util.Map;
import java.util.UUID;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/**
 * Stores OpenAI-compatible model gateway credentials encrypted with AndroidKeyStore
 * (AES-GCM, AAD bound to base URL), supports 1-tap enable/disable toggle without losing
 * the saved key, and can auto-import local API keys from Free AI's api_keys_local.json.
 */
public final class ModelGateway {
    private static final String TAG = "ModelGateway";
    private static final String ALIAS = "com.agy.modelGateway";
    private final Context app;
    private final SharedPreferences prefs;

    public ModelGateway(Context context) {
        app = context.getApplicationContext();
        prefs = app.getSharedPreferences("model_gateway", Context.MODE_PRIVATE);
    }

    public String url() { return prefs.getString("url", ""); }
    public String models() { return prefs.getString("models", ""); }
    public boolean configured() { return prefs.contains("key"); }
    public boolean enabled() { return configured() && prefs.getBoolean("enabled", true); }

    public String headers() {
        if (!prefs.contains("headers")) return "";
        try {
            return decrypt("headers", url());
        } catch (GeneralSecurityException | IOException | RuntimeException e) {
            Log.w(TAG, "Cannot read saved gateway headers.");
            return "";
        }
    }

    public String session() {
        String existing = prefs.getString("session", "");
        if (existing != null && !existing.isEmpty()) return existing;
        String generated = UUID.randomUUID().toString();
        prefs.edit().putString("session", generated).apply();
        return generated;
    }

    /**
     * Reads a locally stored API key from Free AI's api_keys_local.json (if present on device).
     * Never hardcodes any key into the APK.
     */
    public static String readLocalFreeAiKey(Context context, String jsonField) {
        try {
            File f = new File(context.getApplicationContext().getFilesDir(), ".gemini/config/AIAgent/api_keys_local.json");
            if (!f.isFile() || f.length() > 65536) return "";
            byte[] buf = new byte[(int) f.length()];
            try (FileInputStream fis = new FileInputStream(f)) {
                int n = fis.read(buf);
                if (n <= 0) return "";
                JSONObject obj = new JSONObject(new String(buf, 0, n, StandardCharsets.UTF_8));
                return obj.optString(jsonField, "").trim();
            }
        } catch (Exception ignored) {
            return "";
        }
    }

    /**
     * On first launch after upgrade, if ModelGateway is not configured yet and Free AI has a
     * local Gemini API key on device, pre-seed it encrypted in DISABLED state so the user can
     * turn it on with 1 tap whenever Google quota runs out.
     */
    public void ensureAutoImportedFromFreeAi() {
        if (configured()) {
            // Auto-migrate deprecated v3.6.4 default model IDs to verified active models
            String curModels = models();
            if (curModels.contains("llama-3.3-70b-versatile")) {
                prefs.edit().putString("models", "openai/gpt-oss-120b,qwen/qwen3.8-27b").apply();
            } else if (curModels.contains("gemini-2.5-flash")) {
                prefs.edit().putString("models", "gemini-flash-lite-latest,gemini-3.1-flash-lite,gemini-flash-latest").apply();
            }
            return;
        }
        String geminiKey = readLocalFreeAiKey(app, "gemini_api_key");
        if (geminiKey.isEmpty()) return;
        try {
            GatewayConfig cfg = new GatewayConfig(
                    "https://generativelanguage.googleapis.com/v1beta/openai",
                    "gemini-flash-lite-latest, gemini-3.1-flash-lite, gemini-flash-latest",
                    ""
            );
            save(cfg, geminiKey, "", false);
            Log.i(TAG, "Auto-imported local Gemini API key from Free AI (disabled by default).");
        } catch (Exception e) {
            Log.w(TAG, "Auto-import skipped: " + e.getMessage());
        }
    }

    private static SecretKey key() throws GeneralSecurityException, IOException {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        SecretKey existing = (SecretKey) store.getKey(ALIAS, null);
        if (existing != null) return existing;
        KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        generator.init(new KeyGenParameterSpec.Builder(ALIAS,
                KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
        return generator.generateKey();
    }

    private String decrypt(String valueKey, String aad) throws GeneralSecurityException, IOException {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE, key(), new GCMParameterSpec(128,
                Base64.decode(prefs.getString(valueKey + "_iv", ""), Base64.NO_WRAP)));
        cipher.updateAAD(aad.getBytes(StandardCharsets.UTF_8));
        return new String(cipher.doFinal(Base64.decode(prefs.getString(valueKey, ""), Base64.NO_WRAP)),
                StandardCharsets.UTF_8);
    }

    private static void encrypt(SharedPreferences.Editor edit, String valueKey, String value, String aad)
            throws GeneralSecurityException, IOException {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, key());
        cipher.updateAAD(aad.getBytes(StandardCharsets.UTF_8));
        byte[] encrypted = cipher.doFinal(value.getBytes(StandardCharsets.UTF_8));
        edit.putString(valueKey + "_iv", Base64.encodeToString(cipher.getIV(), Base64.NO_WRAP))
                .putString(valueKey, Base64.encodeToString(encrypted, Base64.NO_WRAP));
    }

    public void save(GatewayConfig config, String apiKey, String headers, boolean enableGateway)
            throws GeneralSecurityException, IOException {
        SharedPreferences.Editor edit = prefs.edit();
        if (apiKey == null || apiKey.isEmpty()) {
            if (!configured() || !url().equals(config.url)) {
                throw new IllegalArgumentException("Enter an API key for this base URL.");
            }
            decrypt("key", config.url);
        } else {
            if (!apiKey.matches("[!-~]+")) throw new IllegalArgumentException("Invalid API key.");
            encrypt(edit, "key", apiKey, config.url);
        }
        String trimmed = headers == null ? "" : headers.trim();
        if (trimmed.isEmpty()) {
            edit.remove("headers").remove("headers_iv");
        } else {
            encrypt(edit, "headers", trimmed, config.url);
        }
        if (!edit.putString("url", config.url)
                .putString("models", config.models)
                .putBoolean("enabled", enableGateway)
                .commit()) {
            throw new IOException("Could not save gateway settings");
        }
    }

    public void clear() throws IOException {
        if (!prefs.edit().clear().commit()) throw new IOException("Could not clear gateway settings");
    }

    public void apply(Map<String, String> env) {
        ensureAutoImportedFromFreeAi();
        if (!enabled()) {
            env.remove("AGY_LLM_GATEWAY_URL");
            env.remove("AGY_LLM_GATEWAY_WIRE_PROTOCOL");
            env.remove("AGY_LLM_GATEWAY_API_KEY");
            env.remove("AGY_LLM_GATEWAY_MODELS");
            env.remove("AGY_LLM_GATEWAY_HEADERS");
            return;
        }
        try {
            GatewayConfig config = new GatewayConfig(url(), models(), headers());
            config.apply(env, decrypt("key", config.url), session());
            Log.i(TAG, "External OpenAI Model Gateway ACTIVE -> " + config.url);
        } catch (GeneralSecurityException | IOException | RuntimeException e) {
            Log.w(TAG, "Cannot open gateway settings. Using built-in models.");
            new Handler(Looper.getMainLooper()).post(() -> Toast.makeText(app,
                    "Custom AI Gateway error. Using built-in Google models.",
                    Toast.LENGTH_LONG).show());
        }
    }
}
