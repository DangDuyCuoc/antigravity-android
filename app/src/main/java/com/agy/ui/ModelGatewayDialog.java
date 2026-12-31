package com.agy.ui;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.DialogInterface;
import android.graphics.Color;
import android.text.InputType;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;

import com.agy.core.CoreServerService;
import com.agy.core.GatewayConfig;
import com.agy.core.ModelGateway;

/**
 * Native dialog to toggle and configure an OpenAI-compatible External AI Gateway
 * (Gemini Free, Groq Free, OpenRouter, DeepSeek, Ollama, OpenCode...).
 */
public final class ModelGatewayDialog {

    private ModelGatewayDialog() {}

    public static void show(Activity host) {
        show(host, null);
    }

    public static void show(Activity host, Runnable onSavedCallback) {
        ModelGateway gateway = new ModelGateway(host);
        gateway.ensureAutoImportedFromFreeAi();

        float d = host.getResources().getDisplayMetrics().density;
        int pad = Math.round(16 * d);

        ScrollView scroll = new ScrollView(host);
        LinearLayout form = new LinearLayout(host);
        form.setOrientation(LinearLayout.VERTICAL);
        form.setPadding(pad, Math.round(10 * d), pad, Math.round(10 * d));
        scroll.addView(form);

        // 1. Enable / Disable toggle (keeps encrypted API key saved when disabled)
        Switch enableSwitch = new Switch(host);
        enableSwitch.setText("Bật External AI Gateway (thay model Google)");
        enableSwitch.setChecked(gateway.enabled());
        enableSwitch.setPadding(0, Math.round(4 * d), 0, Math.round(10 * d));
        form.addView(enableSwitch);

        // 2. Quick 1-tap presets (auto-fills key from local Free AI api_keys_local.json if available)
        TextView presetLabel = new TextView(host);
        presetLabel.setText("Chọn nhanh (tự nạp key đã lưu trên máy):");
        presetLabel.setTextSize(12f);
        form.addView(presetLabel);

        LinearLayout presetRow = new LinearLayout(host);
        presetRow.setOrientation(LinearLayout.HORIZONTAL);
        presetRow.setPadding(0, Math.round(4 * d), 0, Math.round(8 * d));
        form.addView(presetRow);

        EditText url = field(host, form, "Base URL (HTTPS hoặc http://localhost)",
                "https://generativelanguage.googleapis.com/v1beta/openai",
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        url.setText(gateway.url());

        EditText key = field(host, form,
                gateway.configured() ? "API Key (đã lưu mã hóa — để trống để giữ nguyên)" : "API Key",
                "sk-... / AIzaSy... / gsk_...",
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);

        EditText models = field(host, form, "Model IDs (cách nhau bằng dấu phẩy, để trống để tự dò)",
                "gemini-flash-lite-latest, gemini-3.1-flash-lite",
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE);
        models.setText(gateway.models());

        EditText headers = field(host, form, "Custom Headers (tùy chọn, dạng Name: value)",
                "HTTP-Referer: https://antigravity.local",
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE);
        headers.setText(gateway.headers());

        addPresetButton(host, presetRow, "Gemini", () -> {
            url.setText("https://generativelanguage.googleapis.com/v1beta/openai");
            models.setText("gemini-flash-lite-latest, gemini-3.1-flash-lite, gemini-flash-latest");
            String k = ModelGateway.readLocalFreeAiKey(host, "gemini_api_key");
            if (!k.isEmpty()) {
                key.setText(k);
                Toast.makeText(host, "Đã nạp sẵn Gemini API Key từ Free AI!", Toast.LENGTH_SHORT).show();
            }
            enableSwitch.setChecked(true);
        });
        addPresetButton(host, presetRow, "Groq", () -> {
            url.setText("https://api.groq.com/openai/v1");
            models.setText("openai/gpt-oss-120b, qwen/qwen3.8-27b");
            String k = ModelGateway.readLocalFreeAiKey(host, "groq_api_key");
            if (!k.isEmpty()) {
                key.setText(k);
                Toast.makeText(host, "Đã nạp sẵn Groq API Key từ Free AI!", Toast.LENGTH_SHORT).show();
            }
            enableSwitch.setChecked(true);
        });
        addPresetButton(host, presetRow, "OpenRouter", () -> {
            url.setText("https://openrouter.ai/api/v1");
            models.setText("openrouter/free");
            String k = ModelGateway.readLocalFreeAiKey(host, "openrouter_api_key");
            if (!k.isEmpty()) {
                key.setText(k);
                Toast.makeText(host, "Đã nạp sẵn OpenRouter Key từ Free AI!", Toast.LENGTH_SHORT).show();
            }
            enableSwitch.setChecked(true);
        });

        TextView info = new TextView(host);
        info.setText("• Hết quota Google → gạt BẬT rồi bấm Lưu (lõi tự khởi động lại trong ~3 giây, giữ nguyên cuộc trò chuyện).\n"
                + "• Hồi quota Google → gạt TẮT rồi bấm Lưu (vẫn nhớ sẵn API key đã mã hóa cho lần sau).");
        info.setTextSize(12f);
        info.setPadding(0, Math.round(6 * d), 0, 0);
        form.addView(info);

        AlertDialog.Builder builder = new AlertDialog.Builder(host)
                .setTitle("External AI Gateway")
                .setView(scroll)
                .setPositiveButton("Lưu & Áp dụng", null)
                .setNegativeButton("Hủy", null);
        if (gateway.configured()) {
            builder.setNeutralButton("Xóa Key", null);
        }

        AlertDialog dialog = builder.create();
        if (dialog.getWindow() != null) {
            dialog.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        }
        dialog.show();

        dialog.getButton(DialogInterface.BUTTON_POSITIVE).setOnClickListener(v ->
                update(host, dialog, gateway, info,
                        url.getText().toString(),
                        models.getText().toString(),
                        headers.getText().toString(),
                        key.getText().toString().trim(),
                        enableSwitch.isChecked(),
                        onSavedCallback));

        if (gateway.configured()) {
            dialog.getButton(DialogInterface.BUTTON_NEUTRAL).setOnClickListener(v ->
                    new AlertDialog.Builder(host)
                            .setMessage("Xóa API Key đã lưu và quay về model mặc định của Google?")
                            .setNegativeButton("Hủy", null)
                            .setPositiveButton("Xóa", (d2, which) ->
                                    update(host, dialog, gateway, info, null, null, null, null, false, onSavedCallback))
                            .show());
        }
    }

    private static void addPresetButton(Activity host, LinearLayout row, String label, Runnable action) {
        Button b = new Button(host);
        b.setText(label);
        b.setAllCaps(false);
        b.setTextSize(12f);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        b.setLayoutParams(lp);
        b.setOnClickListener(v -> action.run());
        row.addView(b);
    }

    private static EditText field(Activity host, LinearLayout form, String label, String hint, int inputType) {
        TextView tv = new TextView(host);
        tv.setText(label);
        tv.setTextSize(12f);
        form.addView(tv);
        EditText et = new EditText(host);
        et.setHint(hint);
        et.setInputType(inputType);
        et.setSingleLine((inputType & InputType.TYPE_TEXT_FLAG_MULTI_LINE) == 0);
        form.addView(et);
        return et;
    }

    private static void update(Activity host, AlertDialog dialog, ModelGateway gateway, TextView info,
                               String url, String models, String headers, String key, boolean enabled,
                               Runnable onSavedCallback) {
        dialog.setCancelable(false);
        setButtonsEnabled(dialog, false);
        new Thread(() -> {
            try {
                if (url == null) {
                    gateway.clear();
                } else {
                    gateway.save(new GatewayConfig(url, models, headers), key, headers, enabled);
                }
                host.runOnUiThread(() -> {
                    if (dialog.isShowing()) dialog.dismiss();
                    if (onSavedCallback != null) onSavedCallback.run();
                    Toast.makeText(host,
                            enabled ? "Đang khởi động lại lõi với External AI Gateway..."
                                    : "Đang khởi động lại lõi về Google Antigravity gốc...",
                            Toast.LENGTH_SHORT).show();
                    CoreServerService.requestRelaunch(host.getApplicationContext());
                });
            } catch (Exception e) {
                String error = e instanceof IllegalArgumentException ? e.getMessage()
                        : "Không lưu được cấu hình. Vui lòng kiểm tra lại API key và thử lại.";
                host.runOnUiThread(() -> {
                    if (!dialog.isShowing()) return;
                    info.setTextColor(Color.parseColor("#EF4444"));
                    info.setText(error);
                    dialog.setCancelable(true);
                    setButtonsEnabled(dialog, true);
                });
            }
        }, "model-gateway-settings").start();
    }

    private static void setButtonsEnabled(AlertDialog dialog, boolean enabled) {
        dialog.getButton(DialogInterface.BUTTON_POSITIVE).setEnabled(enabled);
        dialog.getButton(DialogInterface.BUTTON_NEGATIVE).setEnabled(enabled);
        if (dialog.getButton(DialogInterface.BUTTON_NEUTRAL) != null) {
            dialog.getButton(DialogInterface.BUTTON_NEUTRAL).setEnabled(enabled);
        }
    }
}
