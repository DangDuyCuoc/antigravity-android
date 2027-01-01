package com.agy.core;

import android.Manifest;
import android.content.Context;
import android.content.pm.PackageManager;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.os.Build;
import android.util.Log;

import com.agy.ui.MainActivity;
import com.tinyasr.app.ModelManager;
import com.tinyasr.app.TinyAsrNative;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Offline Vietnamese Speech-to-Text manager powered by TinyASR (Rust JNI).
 * Streams live 16kHz audio from AudioRecord and pushes real-time transcript
 * updates directly into the Antigravity WebView chat composer.
 */
public final class AsrManager {

    private static final String TAG = "AsrManager";
    private static final int SAMPLE_RATE = 16000;
    public static final int REQ_RECORD_AUDIO = 9042;

    private final Context appContext;
    private final ModelManager modelManager;
    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private final AtomicBoolean recording = new AtomicBoolean(false);
    private final AtomicBoolean loading = new AtomicBoolean(false);

    private long modelHandle = 0L;
    private String loadedLang = "";
    private volatile String partialText = "";

    private static AsrManager sShared;

    public static synchronized AsrManager shared(Context context) {
        if (sShared == null) {
            sShared = new AsrManager(context);
        }
        return sShared;
    }

    public AsrManager(Context context) {
        this.appContext = context.getApplicationContext();
        this.modelManager = new ModelManager(this.appContext);
    }

    public boolean isListening() {
        return recording.get();
    }

    public void toggle(final String lang) {
        if (recording.get()) {
            stop();
        } else {
            start(lang);
        }
    }

    public void start(final String langInput) {
        if (recording.get() || loading.get()) return;
        final String lang = "en".equals(langInput) ? "en" : "vi";

        // Check RECORD_AUDIO runtime permission
        if (Build.VERSION.SDK_INT >= 23) {
            if (appContext.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                MainActivity act = MainActivity.activeActivity;
                if (act != null) {
                    act.runOnUiThread(new Runnable() {
                        @Override
                        public void run() {
                            try {
                                act.requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_RECORD_AUDIO);
                            } catch (Exception ignored) {}
                        }
                    });
                }
                notifyWeb("status", "Vui lòng cho phép quyền Micro rồi bấm lại");
                notifyWeb("state", "idle");
                return;
            }
        }

        // Stop TTS so mic does not capture speaker playback
        try {
            TtsManager.shared(appContext).stop();
        } catch (Exception ignored) {}

        loading.set(true);
        notifyWeb("state", "loading");
        executor.execute(new Runnable() {
            @Override
            public void run() {
                try {
                    long handle = ensureModelLoaded(lang);
                    if (handle == 0L) {
                        loading.set(false);
                        notifyWeb("state", "idle");
                        return;
                    }
                    loading.set(false);
                    runRecordingLoop(handle, lang);
                } catch (Throwable t) {
                    Log.e(TAG, "ASR start failed", t);
                    loading.set(false);
                    recording.set(false);
                    notifyWeb("status", "Lỗi TinyASR: " + t.getMessage());
                    notifyWeb("state", "idle");
                }
            }
        });
    }

    public void stop() {
        recording.set(false);
    }

    public void shutdown() {
        recording.set(false);
        executor.execute(new Runnable() {
            @Override
            public void run() {
                if (modelHandle != 0L) {
                    try {
                        TinyAsrNative.nativeFreeModel(modelHandle);
                    } catch (Throwable ignored) {}
                    modelHandle = 0L;
                    loadedLang = "";
                }
            }
        });
    }

    private long ensureModelLoaded(String lang) {
        if (modelHandle != 0L && lang.equals(loadedLang)) {
            return modelHandle;
        }
        try {
            if (!modelManager.isReady(lang)) {
                notifyWeb("status", "Đang tải Model giọng nói offline (~32 MB)...");
                modelManager.ensureModels(lang, new ModelManager.ProgressCallback() {
                    @Override
                    public void onProgress(String message, int percent) {
                        String msg = percent > 0 ? (message + " " + percent + "%") : message;
                        notifyWeb("status", msg);
                    }
                });
            }
            if (modelHandle != 0L) {
                TinyAsrNative.nativeFreeModel(modelHandle);
                modelHandle = 0L;
                loadedLang = "";
            }
            notifyWeb("status", "Đang nạp model nhận diện giọng nói...");
            File asrFile = modelManager.getAsrFile(lang);
            File vadFile = modelManager.getVadFile();
            File paraFile = modelManager.getParaFile();
            String paraPath = (paraFile != null && paraFile.exists() && paraFile.length() > 1000)
                    ? paraFile.getAbsolutePath() : null;
            long h = TinyAsrNative.nativeLoadModel(
                    asrFile.getAbsolutePath(),
                    vadFile.getAbsolutePath(),
                    paraPath
            );
            if (h == 0L) {
                notifyWeb("status", "Lỗi nạp model: " + TinyAsrNative.nativeLastError());
                return 0L;
            }
            modelHandle = h;
            loadedLang = lang;
            return h;
        } catch (Throwable t) {
            Log.e(TAG, "ensureModelLoaded error", t);
            notifyWeb("status", "Lỗi tải model: " + t.getMessage());
            return 0L;
        }
    }

    private void runRecordingLoop(long mHandle, String lang) {
        AudioRecord recorder = null;
        long session = 0L;
        StringBuilder sessionCommitted = new StringBuilder();
        partialText = "";
        try {
            int minBuf = AudioRecord.getMinBufferSize(
                    SAMPLE_RATE,
                    AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT
            );
            int bufSize = Math.max(minBuf * 2, SAMPLE_RATE * 2);
            recorder = new AudioRecord(
                    MediaRecorder.AudioSource.VOICE_RECOGNITION,
                    SAMPLE_RATE,
                    AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT,
                    bufSize
            );
            if (recorder.getState() != AudioRecord.STATE_INITIALIZED) {
                notifyWeb("status", "Không khởi tạo được Micro.");
                return;
            }
            session = TinyAsrNative.nativeSessionNew(mHandle, lang, 0, false);
            if (session == 0L) {
                notifyWeb("status", "Lỗi tạo phiên ASR: " + TinyAsrNative.nativeLastError());
                return;
            }

            recording.set(true);
            notifyWeb("state", "listening");
            notifyWeb("status", "Đang nghe offline (Tiếng Việt)...");

            recorder.startRecording();
            short[] pcm16 = new short[1600]; // 100ms @ 16kHz
            float[] pcmF = new float[1600];

            while (recording.get()) {
                int read = recorder.read(pcm16, 0, pcm16.length);
                if (read > 0) {
                    for (int i = 0; i < read; i++) {
                        pcmF[i] = pcm16[i] / 32768.0f;
                    }
                    String eventsJson = TinyAsrNative.nativeSessionPush(session, pcmF, read);
                    if (eventsJson != null && !eventsJson.isEmpty()) {
                        handleSessionEvents(eventsJson, sessionCommitted);
                    }
                }
            }

            String finishJson = TinyAsrNative.nativeSessionFinish(session);
            if (finishJson != null && !finishJson.isEmpty()) {
                handleSessionEvents(finishJson, sessionCommitted);
            }
            partialText = "";
            String finalStr = sessionCommitted.toString().trim();
            if (!finalStr.isEmpty()) {
                notifyWeb("final", finalStr);
            }
        } catch (Throwable t) {
            Log.e(TAG, "Recording error", t);
            notifyWeb("status", "Lỗi ghi âm: " + t.getMessage());
        } finally {
            recording.set(false);
            if (recorder != null) {
                try { recorder.stop(); } catch (Exception ignored) {}
                try { recorder.release(); } catch (Exception ignored) {}
            }
            if (session != 0L) {
                try { TinyAsrNative.nativeSessionFree(session); } catch (Throwable ignored) {}
            }
            notifyWeb("state", "idle");
        }
    }

    private void handleSessionEvents(String json, StringBuilder sessionCommitted) {
        try {
            JSONArray arr = new JSONArray(json);
            boolean changed = false;
            for (int i = 0; i < arr.length(); i++) {
                JSONObject ev = arr.getJSONObject(i);
                String type = ev.optString("type", "");
                if ("commit".equals(type)) {
                    appendWords(sessionCommitted, ev.optJSONArray("words"));
                    changed = true;
                } else if ("replace".equals(type)) {
                    sessionCommitted.setLength(0);
                    appendWords(sessionCommitted, ev.optJSONArray("words"));
                    changed = true;
                } else if ("partial".equals(type)) {
                    StringBuilder p = new StringBuilder();
                    appendWords(p, ev.optJSONArray("open"));
                    appendWords(p, ev.optJSONArray("tail"));
                    partialText = p.toString();
                    changed = true;
                }
            }
            if (changed) {
                String combined = (sessionCommitted.toString() + " " + partialText).replaceAll("\\s+", " ").trim();
                if (!combined.isEmpty()) {
                    notifyWeb("partial", combined);
                }
            }
        } catch (Exception e) {
            Log.w(TAG, "handleSessionEvents parse warning: " + e.getMessage());
        }
    }

    private static void appendWords(StringBuilder sb, JSONArray words) {
        if (words == null) return;
        for (int i = 0; i < words.length(); i++) {
            Object item = words.opt(i);
            String w = "";
            if (item instanceof JSONObject) {
                w = ((JSONObject) item).optString("word", "");
                if (w.isEmpty()) w = ((JSONObject) item).optString("text", "");
            } else if (item != null) {
                w = String.valueOf(item);
            }
            w = w.trim();
            if (w.isEmpty()) continue;
            if (sb.length() > 0 && !w.startsWith(",") && !w.startsWith(".") && !w.startsWith("?") && !w.startsWith("!")) {
                sb.append(' ');
            }
            sb.append(w);
        }
    }

    private void notifyWeb(String type, String payload) {
        MainActivity act = MainActivity.activeActivity;
        if (act != null) {
            String js = "window.__agyAsrEvent && window.__agyAsrEvent("
                    + JSONObject.quote(type != null ? type : "") + ","
                    + JSONObject.quote(payload != null ? payload : "") + ");";
            act.evalMainJs(js);
        }
    }
}
