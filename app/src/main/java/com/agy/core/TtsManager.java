package com.agy.core;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.util.Log;

import com.agy.ui.MainActivity;

import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Lightweight native Android Text-to-Speech manager for Antigravity.
 * Automatically prefers Vietnamese (vi-VN), chunks long responses safely,
 * and pushes live speaking state callbacks back to the WebView.
 */
public final class TtsManager {

    private static final String TAG = "TtsManager";
    private static final String PREFS = "agy_tts_prefs";
    private static final String KEY_RATE = "speech_rate";
    private static final int MAX_CHUNK_LEN = 800;

    private final Context appContext;
    private TextToSpeech tts;
    private volatile boolean ready = false;
    private volatile boolean initializing = false;
    private volatile boolean speaking = false;
    private volatile String activeMsgId = "";
    private volatile String pendingText = null;
    private volatile String pendingMsgId = null;
    private volatile float speechRate = 1.05f;
    private int lastChunkIndex = 0;

    public TtsManager(Context context) {
        this.appContext = context.getApplicationContext();
        SharedPreferences sp = appContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        this.speechRate = sp.getFloat(KEY_RATE, 1.05f);
    }

    private synchronized void ensureInit() {
        if (ready || initializing) return;
        initializing = true;
        try {
            tts = new TextToSpeech(appContext, new TextToSpeech.OnInitListener() {
                @Override
                public void onInit(int status) {
                    synchronized (TtsManager.this) {
                        initializing = false;
                        if (status == TextToSpeech.SUCCESS && tts != null) {
                            configureVoice();
                            attachListener();
                            ready = true;
                            if (pendingText != null) {
                                String t = pendingText;
                                String m = pendingMsgId;
                                pendingText = null;
                                pendingMsgId = null;
                                speakInternal(t, m);
                            }
                        } else {
                            Log.w(TAG, "TextToSpeech init failed: status=" + status);
                            ready = false;
                            notifyWeb(false, "");
                        }
                    }
                }
            });
        } catch (Exception e) {
            initializing = false;
            Log.w(TAG, "TextToSpeech creation error: " + e.getMessage());
        }
    }

    private void configureVoice() {
        if (tts == null) return;
        try {
            Locale vi = new Locale("vi", "VN");
            int res = tts.isLanguageAvailable(vi);
            if (res >= TextToSpeech.LANG_AVAILABLE) {
                tts.setLanguage(vi);
            } else {
                tts.setLanguage(Locale.getDefault());
            }
            tts.setSpeechRate(speechRate);
            tts.setPitch(1.0f);
        } catch (Exception e) {
            Log.w(TAG, "Voice config warning: " + e.getMessage());
        }
    }

    private void attachListener() {
        if (tts == null) return;
        tts.setOnUtteranceProgressListener(new UtteranceProgressListener() {
            @Override
            public void onStart(String utteranceId) {
                speaking = true;
                notifyWeb(true, activeMsgId);
            }

            @Override
            public void onDone(String utteranceId) {
                if (utteranceId != null && utteranceId.endsWith("_" + lastChunkIndex)) {
                    speaking = false;
                    activeMsgId = "";
                    notifyWeb(false, "");
                }
            }

            @Override
            public void onError(String utteranceId) {
                speaking = false;
                activeMsgId = "";
                notifyWeb(false, "");
            }
        });
    }

    public synchronized boolean speak(String text, String msgId) {
        if (text == null || text.trim().isEmpty()) {
            stop();
            return false;
        }
        String clean = text.trim();
        String id = msgId != null ? msgId : "";
        if (!ready) {
            pendingText = clean;
            pendingMsgId = id;
            activeMsgId = id;
            speaking = true;
            notifyWeb(true, id);
            ensureInit();
            return true;
        }
        return speakInternal(clean, id);
    }

    private boolean speakInternal(String text, String msgId) {
        if (tts == null) return false;
        try {
            tts.setSpeechRate(speechRate);
            List<String> chunks = splitChunks(text, MAX_CHUNK_LEN);
            if (chunks.isEmpty()) return false;
            activeMsgId = msgId;
            speaking = true;
            lastChunkIndex = chunks.size() - 1;
            String batchPrefix = "agy_tts_" + System.currentTimeMillis() + "_";
            for (int i = 0; i < chunks.size(); i++) {
                int mode = (i == 0) ? TextToSpeech.QUEUE_FLUSH : TextToSpeech.QUEUE_ADD;
                Bundle params = new Bundle();
                params.putString(TextToSpeech.Engine.KEY_PARAM_UTTERANCE_ID, batchPrefix + i);
                tts.speak(chunks.get(i), mode, params, batchPrefix + i);
            }
            notifyWeb(true, msgId);
            return true;
        } catch (Exception e) {
            Log.w(TAG, "speak error: " + e.getMessage());
            speaking = false;
            activeMsgId = "";
            notifyWeb(false, "");
            return false;
        }
    }

    public synchronized void stop() {
        pendingText = null;
        pendingMsgId = null;
        speaking = false;
        activeMsgId = "";
        if (tts != null) {
            try {
                tts.stop();
            } catch (Exception ignored) {
            }
        }
        notifyWeb(false, "");
    }

    public boolean isSpeaking() {
        if (tts != null && ready) {
            try {
                return speaking || tts.isSpeaking();
            } catch (Exception ignored) {
            }
        }
        return speaking;
    }

    public synchronized void setRate(float rate) {
        float clamped = Math.max(0.75f, Math.min(2.0f, rate));
        this.speechRate = clamped;
        appContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .edit().putFloat(KEY_RATE, clamped).apply();
        if (tts != null && ready) {
            try {
                tts.setSpeechRate(clamped);
            } catch (Exception ignored) {
            }
        }
    }

    public float getRate() {
        return speechRate;
    }

    public synchronized void shutdown() {
        pendingText = null;
        pendingMsgId = null;
        speaking = false;
        activeMsgId = "";
        ready = false;
        initializing = false;
        if (tts != null) {
            try {
                tts.stop();
                tts.shutdown();
            } catch (Exception ignored) {
            }
            tts = null;
        }
    }

    private void notifyWeb(boolean isSpeaking, String msgId) {
        MainActivity act = MainActivity.activeActivity;
        if (act != null) {
            String js = "window.__agyTtsState && window.__agyTtsState("
                    + (isSpeaking ? "true" : "false") + ","
                    + JSONObject.quote(msgId != null ? msgId : "") + ");";
            act.evalMainJs(js);
        }
    }

    private static List<String> splitChunks(String text, int maxLen) {
        List<String> out = new ArrayList<String>();
        String normalized = text.replace("\r\n", "\n").replaceAll("[ \\t]+", " ").trim();
        if (normalized.length() <= maxLen) {
            if (!normalized.isEmpty()) out.add(normalized);
            return out;
        }
        int start = 0;
        int len = normalized.length();
        while (start < len) {
            int end = Math.min(len, start + maxLen);
            if (end < len) {
                int cut = findBreak(normalized, start, end);
                if (cut > start) end = cut;
            }
            String part = normalized.substring(start, end).trim();
            if (!part.isEmpty()) out.add(part);
            start = end;
        }
        return out;
    }

    private static int findBreak(String s, int start, int end) {
        for (int i = end - 1; i > start + 120; i--) {
            char c = s.charAt(i);
            if (c == '\n' || c == '.' || c == '!' || c == '?' || c == ';') {
                return i + 1;
            }
        }
        for (int i = end - 1; i > start + 120; i--) {
            if (s.charAt(i) == ' ' || s.charAt(i) == ',') {
                return i + 1;
            }
        }
        return end;
    }
}
