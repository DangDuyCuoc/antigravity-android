package com.agy.core;

import android.content.Context;
import android.content.SharedPreferences;
import android.media.AudioAttributes;
import android.media.MediaPlayer;
import android.os.Bundle;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.util.Log;

import com.agy.ui.MainActivity;

import org.json.JSONObject;

import java.io.File;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Dual-Engine Vietnamese Text-to-Speech manager for Antigravity.
 * Supports:
 *  - Edge-TTS neural voices: vi-VN-HoaiMyNeural (Hoai My), vi-VN-NamMinhNeural (Nam Minh)
 *    with true MediaPlayer pause/resume and automatic fallback to offline Android TTS.
 *  - Native Android offline TextToSpeech ("android") with chunk-level pause/resume.
 */
public final class TtsManager {

    private static final String TAG = "TtsManager";
    private static final String PREFS = "agy_tts_prefs";
    private static final String KEY_RATE = "speech_rate";
    private static final String KEY_VOICE = "voice_id";
    public static final String VOICE_HOAIMY = "vi-VN-HoaiMyNeural";
    public static final String VOICE_NAMMINH = "vi-VN-NamMinhNeural";
    public static final String VOICE_ANDROID = "android";
    private static final int MAX_CHUNK_LEN = 700;

    private final Context appContext;
    private final AtomicInteger generation = new AtomicInteger(0);
    private TextToSpeech tts;
    private MediaPlayer mediaPlayer;
    private Process activeEdgeProcess;
    private volatile boolean ready = false;
    private volatile boolean initializing = false;
    private volatile boolean speaking = false;
    private volatile boolean paused = false;
    private volatile boolean usingEdge = false;
    private volatile String activeMsgId = "";
    private volatile String pendingText = null;
    private volatile String pendingMsgId = null;
    private volatile float speechRate = 1.05f;
    private volatile String voiceId = VOICE_HOAIMY;

    // Android TTS chunk state for chunk-level pause/resume
    private List<String> androidChunks = new ArrayList<String>();
    private int androidChunkIndex = 0;
    private int lastChunkIndex = 0;

    private static TtsManager sShared;

    public static synchronized TtsManager shared(Context context) {
        if (sShared == null) {
            sShared = new TtsManager(context);
        }
        return sShared;
    }

    public TtsManager(Context context) {
        this.appContext = context.getApplicationContext();
        SharedPreferences sp = appContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        this.speechRate = sp.getFloat(KEY_RATE, 1.05f);
        this.voiceId = sp.getString(KEY_VOICE, VOICE_HOAIMY);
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
                                speakAndroidInternal(t, m, 0);
                            }
                        } else {
                            Log.w(TAG, "TextToSpeech init failed: status=" + status);
                            ready = false;
                            notifyWeb("idle", "");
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
                if (paused) return;
                if (utteranceId != null) {
                    int idx = utteranceId.lastIndexOf('_');
                    if (idx >= 0) {
                        try {
                            androidChunkIndex = Integer.parseInt(utteranceId.substring(idx + 1));
                        } catch (Exception ignored) {}
                    }
                }
                speaking = true;
                notifyWeb("playing", activeMsgId);
            }

            @Override
            public void onDone(String utteranceId) {
                if (paused) return;
                if (utteranceId != null && utteranceId.endsWith("_" + lastChunkIndex)) {
                    speaking = false;
                    paused = false;
                    activeMsgId = "";
                    androidChunks.clear();
                    androidChunkIndex = 0;
                    notifyWeb("idle", "");
                }
            }

            @Override
            public void onError(String utteranceId) {
                if (paused) return;
                speaking = false;
                paused = false;
                activeMsgId = "";
                notifyWeb("idle", "");
            }
        });
    }

    public synchronized boolean speak(String text, String msgId) {
        if (text == null || text.trim().isEmpty()) {
            stop();
            return false;
        }
        stopPlaybackOnly();
        final int gen = generation.incrementAndGet();
        final String clean = text.trim();
        final String id = msgId != null ? msgId : "";
        final String chosenVoice = this.voiceId;
        this.paused = false;

        if (!VOICE_ANDROID.equals(chosenVoice)) {
            usingEdge = true;
            activeMsgId = id;
            speaking = true;
            notifyWeb("playing", id);
            new Thread(new Runnable() {
                @Override
                public void run() {
                    boolean ok = speakEdgePipeline(clean, id, chosenVoice, gen);
                    if (!ok && generation.get() == gen) {
                        Log.w(TAG, "Edge-TTS failed; falling back to offline Android TTS");
                        speakAndroid(clean, id, 0);
                    }
                }
            }, "AgyEdgeTts").start();
            return true;
        }
        return speakAndroid(clean, id, 0);
    }

    private synchronized boolean speakAndroid(String clean, String id, int startChunk) {
        usingEdge = false;
        if (!ready) {
            pendingText = clean;
            pendingMsgId = id;
            activeMsgId = id;
            speaking = true;
            paused = false;
            notifyWeb("playing", id);
            ensureInit();
            return true;
        }
        return speakAndroidInternal(clean, id, startChunk);
    }

    private boolean speakAndroidInternal(String text, String msgId, int startChunk) {
        if (tts == null) return false;
        try {
            tts.setSpeechRate(speechRate);
            List<String> chunks = (startChunk == 0 || androidChunks.isEmpty())
                    ? splitChunks(text, MAX_CHUNK_LEN)
                    : androidChunks;
            if (chunks.isEmpty()) return false;
            androidChunks = chunks;
            int from = Math.max(0, Math.min(startChunk, chunks.size() - 1));
            androidChunkIndex = from;
            activeMsgId = msgId;
            speaking = true;
            paused = false;
            lastChunkIndex = chunks.size() - 1;
            String batchPrefix = "agy_tts_" + System.currentTimeMillis() + "_";
            for (int i = from; i < chunks.size(); i++) {
                int mode = (i == from) ? TextToSpeech.QUEUE_FLUSH : TextToSpeech.QUEUE_ADD;
                Bundle params = new Bundle();
                params.putString(TextToSpeech.Engine.KEY_PARAM_UTTERANCE_ID, batchPrefix + i);
                tts.speak(chunks.get(i), mode, params, batchPrefix + i);
            }
            notifyWeb("playing", msgId);
            return true;
        } catch (Exception e) {
            Log.w(TAG, "speak error: " + e.getMessage());
            speaking = false;
            paused = false;
            activeMsgId = "";
            notifyWeb("idle", "");
            return false;
        }
    }

    public synchronized void pause() {
        if (!speaking || paused) return;
        paused = true;
        if (usingEdge) {
            if (mediaPlayer != null) {
                try {
                    if (mediaPlayer.isPlaying()) {
                        mediaPlayer.pause();
                    }
                } catch (Exception ignored) {}
            }
        } else {
            if (tts != null) {
                try { tts.stop(); } catch (Exception ignored) {}
            }
        }
        notifyWeb("paused", activeMsgId);
    }

    public synchronized void resume() {
        if (!speaking || !paused) return;
        paused = false;
        if (usingEdge) {
            if (mediaPlayer != null) {
                try {
                    mediaPlayer.start();
                } catch (Exception ignored) {}
            }
            notifyWeb("playing", activeMsgId);
        } else {
            if (!androidChunks.isEmpty()) {
                speakAndroidInternal("", activeMsgId, androidChunkIndex);
            } else {
                speaking = false;
                activeMsgId = "";
                notifyWeb("idle", "");
            }
        }
    }

    public synchronized void togglePause() {
        if (!speaking) return;
        if (paused) {
            resume();
        } else {
            pause();
        }
    }

    private boolean speakEdgePipeline(String text, String msgId, String voice, int gen) {
        File pyBin = new File(appContext.getFilesDir(), "usr/bin/python3");
        if (!pyBin.isFile()) {
            return false;
        }
        List<String> chunks = splitChunks(text, 550);
        if (chunks.isEmpty()) return false;

        File cacheDir = new File(appContext.getCacheDir(), "agy_tts");
        if (!cacheDir.exists()) cacheDir.mkdirs();

        String filesDir = appContext.getFilesDir().getAbsolutePath();
        String usrDir = new File(appContext.getFilesDir(), "usr").getAbsolutePath();
        String certPem = new File(appContext.getFilesDir(), "usr/etc/tls/cert.pem").getAbsolutePath();
        String opensslCnf = new File(appContext.getFilesDir(), "usr/etc/tls/openssl.cnf").getAbsolutePath();

        for (int i = 0; i < chunks.size(); i++) {
            if (generation.get() != gen) return true;
            // Wait if user paused between chunks
            while (paused && generation.get() == gen) {
                try { Thread.sleep(150); } catch (InterruptedException ignored) { break; }
            }
            if (generation.get() != gen) return true;

            File outMp3 = new File(cacheDir, "chunk_" + gen + "_" + i + ".mp3");
            boolean synthesized = false;
            for (int attempt = 0; attempt < 2 && !synthesized; attempt++) {
                if (generation.get() != gen) return true;
                if (outMp3.exists()) outMp3.delete();
                try {
                    String pyCode = "import asyncio,os,edge_tts\n"
                            + "async def go():\n"
                            + "    c=edge_tts.Communicate(os.environ['AGY_TTS_TEXT'],os.environ['AGY_TTS_VOICE'])\n"
                            + "    await c.save(os.environ['AGY_TTS_OUT'])\n"
                            + "asyncio.run(go())\n";
                    ProcessBuilder pb = new ProcessBuilder(pyBin.getAbsolutePath(), "-c", pyCode);
                    pb.environment().put("HOME", filesDir);
                    pb.environment().put("PREFIX", usrDir);
                    pb.environment().put("TMPDIR", cacheDir.getAbsolutePath());
                    pb.environment().put("LANG", "C.UTF-8");
                    pb.environment().put("LC_ALL", "C.UTF-8");
                    pb.environment().put("LD_LIBRARY_PATH", new File(appContext.getFilesDir(), "usr/lib").getAbsolutePath());
                    pb.environment().put("SSL_CERT_FILE", certPem);
                    pb.environment().put("CURL_CA_BUNDLE", certPem);
                    pb.environment().put("OPENSSL_CONF", opensslCnf);
                    pb.environment().put("AGY_TTS_TEXT", chunks.get(i));
                    pb.environment().put("AGY_TTS_VOICE", voice);
                    pb.environment().put("AGY_TTS_OUT", outMp3.getAbsolutePath());
                    pb.redirectErrorStream(true);
                    Process p = pb.start();
                    synchronized (this) {
                        if (generation.get() != gen) {
                            p.destroyForcibly();
                            return true;
                        }
                        activeEdgeProcess = p;
                    }
                    int rc = p.waitFor();
                    synchronized (this) {
                        if (activeEdgeProcess == p) activeEdgeProcess = null;
                    }
                    if (generation.get() != gen) {
                        outMp3.delete();
                        return true;
                    }
                    if (rc == 0 && outMp3.isFile() && outMp3.length() >= 256) {
                        synthesized = true;
                    } else {
                        outMp3.delete();
                        if (attempt == 0) {
                            try { Thread.sleep(300); } catch (InterruptedException ignored) {}
                        }
                    }
                } catch (Exception e) {
                    Log.w(TAG, "Edge-TTS synth error: " + e.getMessage());
                    outMp3.delete();
                }
            }
            if (!synthesized) {
                return (i > 0);
            }
            if (!playMp3Sync(outMp3, gen)) {
                outMp3.delete();
                return (i > 0);
            }
            outMp3.delete();
        }
        if (generation.get() == gen) {
            speaking = false;
            paused = false;
            activeMsgId = "";
            notifyWeb("idle", "");
        }
        return true;
    }

    private boolean playMp3Sync(File mp3, final int gen) {
        final Object lock = new Object();
        final boolean[] finished = new boolean[]{false};
        final boolean[] ok = new boolean[]{true};
        MediaPlayer mp = null;
        try {
            mp = new MediaPlayer();
            mp.setAudioAttributes(new AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_MEDIA)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build());
            mp.setDataSource(mp3.getAbsolutePath());
            mp.setOnCompletionListener(new MediaPlayer.OnCompletionListener() {
                @Override
                public void onCompletion(MediaPlayer m) {
                    synchronized (lock) {
                        finished[0] = true;
                        lock.notifyAll();
                    }
                }
            });
            mp.setOnErrorListener(new MediaPlayer.OnErrorListener() {
                @Override
                public boolean onError(MediaPlayer m, int what, int extra) {
                    synchronized (lock) {
                        ok[0] = false;
                        finished[0] = true;
                        lock.notifyAll();
                    }
                    return true;
                }
            });
            mp.prepare();
            try {
                if (android.os.Build.VERSION.SDK_INT >= 23 && Math.abs(speechRate - 1.0f) > 0.02f) {
                    mp.setPlaybackParams(mp.getPlaybackParams().setSpeed(speechRate));
                }
            } catch (Exception ignored) {}
            synchronized (this) {
                if (generation.get() != gen) {
                    mp.release();
                    return true;
                }
                mediaPlayer = mp;
            }
            // Respect pause if user tapped Pause right while chunk was synthesizing
            if (!paused) {
                mp.start();
            }
            synchronized (lock) {
                while ((!finished[0] || paused) && generation.get() == gen) {
                    lock.wait(200);
                }
            }
            return ok[0];
        } catch (Exception e) {
            Log.w(TAG, "MediaPlayer error: " + e.getMessage());
            return false;
        } finally {
            synchronized (this) {
                if (mediaPlayer == mp) mediaPlayer = null;
            }
            if (mp != null) {
                try { if (mp.isPlaying()) mp.stop(); } catch (Exception ignored) {}
                try { mp.release(); } catch (Exception ignored) {}
            }
        }
    }

    private synchronized void stopPlaybackOnly() {
        pendingText = null;
        pendingMsgId = null;
        paused = false;
        androidChunks.clear();
        androidChunkIndex = 0;
        if (activeEdgeProcess != null) {
            try { activeEdgeProcess.destroyForcibly(); } catch (Exception ignored) {}
            activeEdgeProcess = null;
        }
        if (mediaPlayer != null) {
            try { if (mediaPlayer.isPlaying()) mediaPlayer.stop(); } catch (Exception ignored) {}
            try { mediaPlayer.release(); } catch (Exception ignored) {}
            mediaPlayer = null;
        }
        if (tts != null) {
            try { tts.stop(); } catch (Exception ignored) {}
        }
    }

    public synchronized void stop() {
        generation.incrementAndGet();
        stopPlaybackOnly();
        speaking = false;
        paused = false;
        activeMsgId = "";
        notifyWeb("idle", "");
    }

    public boolean isSpeaking() {
        return speaking && !paused;
    }

    public boolean isPaused() {
        return speaking && paused;
    }

    public synchronized void setRate(float rate) {
        float clamped = Math.max(0.75f, Math.min(2.0f, rate));
        this.speechRate = clamped;
        appContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .edit().putFloat(KEY_RATE, clamped).apply();
        if (tts != null && ready) {
            try { tts.setSpeechRate(clamped); } catch (Exception ignored) {}
        }
    }

    public float getRate() {
        return speechRate;
    }

    public synchronized void setVoice(String voice) {
        String v = (voice != null && !voice.trim().isEmpty()) ? voice.trim() : VOICE_HOAIMY;
        this.voiceId = v;
        appContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .edit().putString(KEY_VOICE, v).apply();
    }

    public String getVoice() {
        return voiceId;
    }

    public synchronized void shutdown() {
        generation.incrementAndGet();
        stopPlaybackOnly();
        speaking = false;
        paused = false;
        activeMsgId = "";
        ready = false;
        initializing = false;
        if (tts != null) {
            try { tts.shutdown(); } catch (Exception ignored) {}
            tts = null;
        }
    }

    private void notifyWeb(String state, String msgId) {
        MainActivity act = MainActivity.activeActivity;
        if (act != null) {
            String js = "window.__agyTtsState && window.__agyTtsState("
                    + JSONObject.quote(state != null ? state : "idle") + ","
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
