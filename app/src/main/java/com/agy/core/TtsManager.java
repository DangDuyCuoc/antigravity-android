package com.agy.core;

import android.content.Context;
import android.content.SharedPreferences;
import android.media.AudioAttributes;
import android.media.MediaPlayer;
import android.os.Bundle;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.util.Base64;
import android.util.Log;

import com.agy.ui.MainActivity;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;

import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/**
 * Multi-Engine Vietnamese Text-to-Speech manager for Antigravity.
 * Supports:
 *  - Google Gemini 2.5 Flash TTS ("gemini:Aoede", "gemini:Puck") — ultra-natural expressive voice
 *    using the user's configured Gemini API key (AES-GCM decrypted from custom_models.json),
 *    written as 24kHz 16-bit PCM WAV and played via MediaPlayer.
 *  - Edge-TTS neural voices ("vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural") via MediaPlayer.
 *  - Native Android offline TextToSpeech ("android") with chunk-level pause/resume.
 * All public control methods are non-blocking so WebView JS calls can never hang.
 */
public final class TtsManager {

    private static final String TAG = "TtsManager";
    private static final String PREFS = "agy_tts_prefs";
    private static final String KEY_RATE = "speech_rate";
    private static final String KEY_VOICE = "voice_id";
    public static final String VOICE_GEMINI_AOEDE = "gemini:Aoede";
    public static final String VOICE_GEMINI_PUCK = "gemini:Puck";
    public static final String VOICE_HOAIMY = "vi-VN-HoaiMyNeural";
    public static final String VOICE_NAMMINH = "vi-VN-NamMinhNeural";
    public static final String VOICE_ANDROID = "android";
    private static final int MAX_CHUNK_LEN = 700;

    private final Context appContext;
    private final AtomicInteger generation = new AtomicInteger(0);
    private final ExecutorService cmdExecutor = Executors.newSingleThreadExecutor();
    private final Object mpLock = new Object();

    private TextToSpeech tts;
    private MediaPlayer mediaPlayer;
    private Process activeEdgeProcess;
    private volatile boolean ready = false;
    private volatile boolean initializing = false;
    private volatile boolean speaking = false;
    private volatile boolean paused = false;
    private volatile boolean usingMediaPlayer = false;
    private volatile String activeMsgId = "";
    private volatile String pendingText = null;
    private volatile String pendingMsgId = null;
    private volatile float speechRate = 1.05f;
    private volatile String voiceId = VOICE_GEMINI_AOEDE;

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
        this.voiceId = sp.getString(KEY_VOICE, VOICE_GEMINI_AOEDE);
    }

    private void ensureInit() {
        if (ready || initializing) return;
        initializing = true;
        try {
            tts = new TextToSpeech(appContext, new TextToSpeech.OnInitListener() {
                @Override
                public void onInit(int status) {
                    initializing = false;
                    if (status == TextToSpeech.SUCCESS && tts != null) {
                        configureVoice();
                        attachListener();
                        ready = true;
                        final String t = pendingText;
                        final String m = pendingMsgId;
                        pendingText = null;
                        pendingMsgId = null;
                        if (t != null) {
                            cmdExecutor.execute(new Runnable() {
                                @Override
                                public void run() {
                                    speakAndroidInternal(t, m, 0);
                                }
                            });
                        }
                    } else {
                        Log.w(TAG, "TextToSpeech init failed: status=" + status);
                        ready = false;
                        notifyWeb("idle", "");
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

    // --- Public non-blocking API (safe to call from WebView @JavascriptInterface) ---

    public boolean speak(final String text, final String msgId) {
        if (text == null || text.trim().isEmpty()) {
            stop();
            return false;
        }
        final String clean = text.trim();
        final String id = msgId != null ? msgId : "";
        final int gen = generation.incrementAndGet();
        final String chosenVoice = this.voiceId;
        this.paused = false;
        this.speaking = true;
        this.activeMsgId = id;
        notifyWeb("playing", id);

        cmdExecutor.execute(new Runnable() {
            @Override
            public void run() {
                stopPlaybackOnly();
                if (generation.get() != gen) return;
                if (VOICE_ANDROID.equals(chosenVoice)) {
                    speakAndroid(clean, id, 0);
                    return;
                }
                usingMediaPlayer = true;
                new Thread(new Runnable() {
                    @Override
                    public void run() {
                        boolean ok = false;
                        if (chosenVoice.startsWith("gemini:")) {
                            String gVoice = chosenVoice.substring("gemini:".length());
                            ok = speakGeminiPipeline(clean, gVoice, gen);
                            if (!ok && generation.get() == gen) {
                                Log.w(TAG, "Gemini TTS unavailable; falling back to Edge Hoai My");
                                ok = speakEdgePipeline(clean, VOICE_HOAIMY, gen);
                            }
                        } else {
                            ok = speakEdgePipeline(clean, chosenVoice, gen);
                        }
                        if (!ok && generation.get() == gen) {
                            Log.w(TAG, "Online TTS failed; falling back to offline Android TTS");
                            speakAndroid(clean, id, 0);
                        }
                    }
                }, "AgyTtsWorker").start();
            }
        });
        return true;
    }

    public void pause() {
        if (!speaking || paused) return;
        paused = true;
        notifyWeb("paused", activeMsgId);
        cmdExecutor.execute(new Runnable() {
            @Override
            public void run() {
                if (!paused) return;
                if (usingMediaPlayer) {
                    synchronized (mpLock) {
                        if (mediaPlayer != null) {
                            try {
                                if (mediaPlayer.isPlaying()) {
                                    mediaPlayer.pause();
                                }
                            } catch (Exception e) {
                                Log.w(TAG, "MediaPlayer pause err: " + e.getMessage());
                            }
                        }
                    }
                } else {
                    if (tts != null) {
                        try { tts.stop(); } catch (Exception ignored) {}
                    }
                }
            }
        });
    }

    public void resume() {
        if (!speaking || !paused) return;
        paused = false;
        notifyWeb("playing", activeMsgId);
        cmdExecutor.execute(new Runnable() {
            @Override
            public void run() {
                if (paused || !speaking) return;
                if (usingMediaPlayer) {
                    synchronized (mpLock) {
                        if (mediaPlayer != null) {
                            try {
                                mediaPlayer.start();
                            } catch (Exception e) {
                                Log.w(TAG, "MediaPlayer resume err: " + e.getMessage());
                            }
                        }
                    }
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
        });
    }

    public void togglePause() {
        if (!speaking) return;
        if (paused) {
            resume();
        } else {
            pause();
        }
    }

    public void stop() {
        generation.incrementAndGet();
        speaking = false;
        paused = false;
        activeMsgId = "";
        notifyWeb("idle", "");
        cmdExecutor.execute(new Runnable() {
            @Override
            public void run() {
                stopPlaybackOnly();
            }
        });
    }

    public boolean isSpeaking() {
        return speaking && !paused;
    }

    public boolean isPaused() {
        return speaking && paused;
    }

    public void setRate(float rate) {
        final float clamped = Math.max(0.75f, Math.min(2.0f, rate));
        this.speechRate = clamped;
        appContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .edit().putFloat(KEY_RATE, clamped).apply();
        cmdExecutor.execute(new Runnable() {
            @Override
            public void run() {
                if (tts != null && ready) {
                    try { tts.setSpeechRate(clamped); } catch (Exception ignored) {}
                }
            }
        });
    }

    public float getRate() {
        return speechRate;
    }

    public void setVoice(String voice) {
        String v = (voice != null && !voice.trim().isEmpty()) ? voice.trim() : VOICE_GEMINI_AOEDE;
        this.voiceId = v;
        appContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .edit().putString(KEY_VOICE, v).apply();
    }

    public String getVoice() {
        return voiceId;
    }

    public void shutdown() {
        generation.incrementAndGet();
        speaking = false;
        paused = false;
        activeMsgId = "";
        cmdExecutor.execute(new Runnable() {
            @Override
            public void run() {
                stopPlaybackOnly();
                ready = false;
                initializing = false;
                if (tts != null) {
                    try { tts.shutdown(); } catch (Exception ignored) {}
                    tts = null;
                }
            }
        });
    }

    // --- Engine 1: Google Gemini 2.5 Flash TTS (Single-shot for <=900 chars, balanced 2-thread prefetch for long) ---

    private boolean speakGeminiPipeline(final String text, final String voiceName, final int gen) {
        final String apiKey = readGeminiApiKey();
        if (apiKey == null || apiKey.isEmpty()) {
            Log.w(TAG, "No Gemini API key found in custom_models.json");
            return false;
        }
        final List<String> chunks = (text.length() <= 900)
                ? java.util.Collections.singletonList(text)
                : splitChunks(text, 380);
        if (chunks.isEmpty()) return false;

        final File cacheDir = new File(appContext.getCacheDir(), "agy_tts");
        if (!cacheDir.exists()) cacheDir.mkdirs();

        ExecutorService prefetchPool = Executors.newFixedThreadPool(Math.min(2, chunks.size()));
        try {
            List<java.util.concurrent.Future<File>> futures = new ArrayList<java.util.concurrent.Future<File>>();
            for (int i = 0; i < chunks.size(); i++) {
                final int idx = i;
                futures.add(prefetchPool.submit(new java.util.concurrent.Callable<File>() {
                    @Override
                    public File call() {
                        if (generation.get() != gen) return null;
                        return synthGeminiChunk(apiKey, chunks.get(idx), voiceName, cacheDir, gen, idx);
                    }
                }));
            }

            for (int i = 0; i < chunks.size(); i++) {
                if (generation.get() != gen) return true;
                while (paused && generation.get() == gen) {
                    try { Thread.sleep(150); } catch (InterruptedException ignored) { break; }
                }
                if (generation.get() != gen) return true;

                File curWav = null;
                try {
                    curWav = futures.get(i).get();
                } catch (Exception e) {
                    Log.w(TAG, "Gemini prefetch wait err: " + e.getMessage());
                }
                if (generation.get() != gen) {
                    if (curWav != null) curWav.delete();
                    return true;
                }
                if (curWav == null || !curWav.isFile()) {
                    return (i > 0);
                }

                boolean played = playAudioFileSync(curWav, gen);
                curWav.delete();
                if (!played) {
                    return (i > 0);
                }
            }
        } finally {
            prefetchPool.shutdownNow();
        }
        if (generation.get() == gen) {
            speaking = false;
            paused = false;
            activeMsgId = "";
            notifyWeb("idle", "");
        }
        return true;
    }

    private File synthGeminiChunk(String apiKey, String chunkText, String voiceName, File cacheDir, int gen, int idx) {
        if (generation.get() != gen) return null;
        File outWav = new File(cacheDir, "gemini_" + gen + "_" + idx + ".wav");
        if (outWav.exists()) outWav.delete();
        byte[] pcm = fetchGeminiTtsPcm(apiKey, chunkText, voiceName);
        if (generation.get() != gen || pcm == null || pcm.length < 512) return null;
        if (!writePcmAsWav(pcm, 24000, 1, 16, outWav)) {
            outWav.delete();
            return null;
        }
        return outWav;
    }

    private byte[] fetchGeminiTtsPcm(String apiKey, String text, String voiceName) {
        HttpURLConnection conn = null;
        try {
            URL url = new URL("https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-preview-tts:generateContent?key=" + apiKey);
            conn = (HttpURLConnection) url.openConnection();
            conn.setRequestMethod("POST");
            conn.setConnectTimeout(10000);
            conn.setReadTimeout(25000);
            conn.setDoOutput(true);
            conn.setRequestProperty("Content-Type", "application/json");

            JSONObject part = new JSONObject();
            part.put("text", text);
            JSONObject content = new JSONObject();
            content.put("parts", new JSONArray().put(part));

            JSONObject prebuilt = new JSONObject();
            prebuilt.put("voiceName", voiceName);
            JSONObject voiceCfg = new JSONObject();
            voiceCfg.put("prebuiltVoiceConfig", prebuilt);
            JSONObject speechCfg = new JSONObject();
            speechCfg.put("voiceConfig", voiceCfg);

            JSONObject genCfg = new JSONObject();
            genCfg.put("responseModalities", new JSONArray().put("AUDIO"));
            genCfg.put("speechConfig", speechCfg);

            JSONObject body = new JSONObject();
            body.put("contents", new JSONArray().put(content));
            body.put("generationConfig", genCfg);

            byte[] payload = body.toString().getBytes(StandardCharsets.UTF_8);
            conn.setFixedLengthStreamingMode(payload.length);
            try (OutputStream os = conn.getOutputStream()) {
                os.write(payload);
            }
            int code = conn.getResponseCode();
            if (code < 200 || code >= 300) {
                Log.w(TAG, "Gemini TTS HTTP " + code);
                return null;
            }
            ByteArrayOutputStream baos = new ByteArrayOutputStream();
            try (InputStream is = conn.getInputStream()) {
                byte[] buf = new byte[16384];
                int n;
                while ((n = is.read(buf)) > 0) baos.write(buf, 0, n);
            }
            JSONObject resp = new JSONObject(baos.toString("UTF-8"));
            JSONArray cands = resp.optJSONArray("candidates");
            if (cands == null || cands.length() == 0) return null;
            JSONObject cand0 = cands.getJSONObject(0);
            JSONArray parts = cand0.getJSONObject("content").getJSONArray("parts");
            for (int i = 0; i < parts.length(); i++) {
                JSONObject inline = parts.getJSONObject(i).optJSONObject("inlineData");
                if (inline != null && inline.has("data")) {
                    return Base64.decode(inline.getString("data"), Base64.DEFAULT);
                }
            }
            return null;
        } catch (Exception e) {
            Log.w(TAG, "Gemini TTS fetch error: " + e.getMessage());
            return null;
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    private String readGeminiApiKey() {
        try {
            File dir = new File(appContext.getFilesDir(), ".gemini/antigravity");
            File modelsFile = new File(dir, "custom_models.json");
            File keyFile = new File(dir, ".model-credentials-key");
            if (!modelsFile.isFile()) return null;
            byte[] jsonBytes = readFileBytes(modelsFile);
            if (jsonBytes == null) return null;
            JSONObject root = new JSONObject(new String(jsonBytes, StandardCharsets.UTF_8));
            JSONArray models = root.optJSONArray("models");
            if (models == null) return null;
            for (int i = 0; i < models.length(); i++) {
                JSONObject m = models.getJSONObject(i);
                if (!"google".equals(m.optString("provider", ""))) continue;
                String ak = m.optString("apiKey", "").trim();
                if (ak.isEmpty()) continue;
                if (!ak.startsWith("local-gcm:")) {
                    return ak;
                }
                if (!keyFile.isFile()) continue;
                byte[] aesKey = readFileBytes(keyFile);
                if (aesKey == null || aesKey.length != 32) continue;
                byte[] raw = Base64.decode(ak.substring("local-gcm:".length()), Base64.DEFAULT);
                if (raw.length <= 28) continue;
                byte[] iv = new byte[12];
                byte[] tag = new byte[16];
                byte[] enc = new byte[raw.length - 28];
                System.arraycopy(raw, 0, iv, 0, 12);
                System.arraycopy(raw, 12, tag, 0, 16);
                System.arraycopy(raw, 28, enc, 0, enc.length);
                byte[] combined = new byte[enc.length + 16];
                System.arraycopy(enc, 0, combined, 0, enc.length);
                System.arraycopy(tag, 0, combined, enc.length, 16);
                Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
                cipher.init(Cipher.DECRYPT_MODE, new SecretKeySpec(aesKey, "AES"), new GCMParameterSpec(128, iv));
                byte[] plain = cipher.doFinal(combined);
                String decoded = new String(plain, StandardCharsets.UTF_8).trim();
                if (!decoded.isEmpty()) return decoded;
            }
        } catch (Exception e) {
            Log.w(TAG, "readGeminiApiKey error: " + e.getMessage());
        }
        return null;
    }

    private static byte[] readFileBytes(File f) {
        try (FileInputStream fis = new FileInputStream(f)) {
            ByteArrayOutputStream baos = new ByteArrayOutputStream();
            byte[] buf = new byte[4096];
            int n;
            while ((n = fis.read(buf)) > 0) baos.write(buf, 0, n);
            return baos.toByteArray();
        } catch (Exception e) {
            return null;
        }
    }

    private static boolean writePcmAsWav(byte[] pcm, int sampleRate, int channels, int bitsPerSample, File outFile) {
        try (FileOutputStream fos = new FileOutputStream(outFile)) {
            int byteRate = sampleRate * channels * bitsPerSample / 8;
            int blockAlign = channels * bitsPerSample / 8;
            int dataLen = pcm.length;
            int chunkSize = 36 + dataLen;
            byte[] h = new byte[44];
            h[0]='R'; h[1]='I'; h[2]='F'; h[3]='F';
            writeLeInt(h, 4, chunkSize);
            h[8]='W'; h[9]='A'; h[10]='V'; h[11]='E';
            h[12]='f'; h[13]='m'; h[14]='t'; h[15]=' ';
            writeLeInt(h, 16, 16);
            writeLeShort(h, 20, 1);
            writeLeShort(h, 22, channels);
            writeLeInt(h, 24, sampleRate);
            writeLeInt(h, 28, byteRate);
            writeLeShort(h, 32, blockAlign);
            writeLeShort(h, 34, bitsPerSample);
            h[36]='d'; h[37]='a'; h[38]='t'; h[39]='a';
            writeLeInt(h, 40, dataLen);
            fos.write(h);
            fos.write(pcm);
            return true;
        } catch (Exception e) {
            Log.w(TAG, "writePcmAsWav error: " + e.getMessage());
            return false;
        }
    }

    private static void writeLeInt(byte[] b, int off, int v) {
        b[off]     = (byte) (v & 0xff);
        b[off + 1] = (byte) ((v >>> 8) & 0xff);
        b[off + 2] = (byte) ((v >>> 16) & 0xff);
        b[off + 3] = (byte) ((v >>> 24) & 0xff);
    }

    private static void writeLeShort(byte[] b, int off, int v) {
        b[off]     = (byte) (v & 0xff);
        b[off + 1] = (byte) ((v >>> 8) & 0xff);
    }

    // --- Engine 2: Edge-TTS Neural Voices (Single continuous MP3 up to 2500 chars -> zero gaps) ---

    private boolean speakEdgePipeline(final String text, final String voice, final int gen) {
        final File pyBin = new File(appContext.getFilesDir(), "usr/bin/python3");
        if (!pyBin.isFile()) return false;
        final List<String> chunks = (text.length() <= 2500)
                ? java.util.Collections.singletonList(text)
                : splitChunks(text, 2000);
        if (chunks.isEmpty()) return false;

        final File cacheDir = new File(appContext.getCacheDir(), "agy_tts");
        if (!cacheDir.exists()) cacheDir.mkdirs();

        ExecutorService prefetchPool = Executors.newSingleThreadExecutor();
        try {
            java.util.concurrent.Future<File> nextFuture = prefetchPool.submit(new java.util.concurrent.Callable<File>() {
                @Override
                public File call() {
                    return synthEdgeChunk(pyBin, chunks.get(0), voice, cacheDir, gen, 0);
                }
            });

            for (int i = 0; i < chunks.size(); i++) {
                if (generation.get() != gen) {
                    nextFuture.cancel(true);
                    return true;
                }
                while (paused && generation.get() == gen) {
                    try { Thread.sleep(150); } catch (InterruptedException ignored) { break; }
                }
                if (generation.get() != gen) return true;

                File curMp3 = null;
                try {
                    curMp3 = nextFuture.get();
                } catch (Exception e) {
                    Log.w(TAG, "Edge prefetch wait err: " + e.getMessage());
                }
                if (generation.get() != gen) {
                    if (curMp3 != null) curMp3.delete();
                    return true;
                }
                if (curMp3 == null || !curMp3.isFile()) return (i > 0);

                final int nextIdx = i + 1;
                if (nextIdx < chunks.size()) {
                    nextFuture = prefetchPool.submit(new java.util.concurrent.Callable<File>() {
                        @Override
                        public File call() {
                            if (generation.get() != gen) return null;
                            return synthEdgeChunk(pyBin, chunks.get(nextIdx), voice, cacheDir, gen, nextIdx);
                        }
                    });
                }

                boolean played = playAudioFileSync(curMp3, gen);
                curMp3.delete();
                if (!played) return (i > 0);
            }
        } finally {
            prefetchPool.shutdownNow();
        }
        if (generation.get() == gen) {
            speaking = false;
            paused = false;
            activeMsgId = "";
            notifyWeb("idle", "");
        }
        return true;
    }

    private File synthEdgeChunk(File pyBin, String chunkText, String voice, File cacheDir, int gen, int idx) {
        String filesDir = appContext.getFilesDir().getAbsolutePath();
        String usrDir = new File(appContext.getFilesDir(), "usr").getAbsolutePath();
        String certPem = new File(appContext.getFilesDir(), "usr/etc/tls/cert.pem").getAbsolutePath();
        String opensslCnf = new File(appContext.getFilesDir(), "usr/etc/tls/openssl.cnf").getAbsolutePath();
        File outMp3 = new File(cacheDir, "chunk_" + gen + "_" + idx + ".mp3");

        for (int attempt = 0; attempt < 2; attempt++) {
            if (generation.get() != gen) return null;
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
                pb.environment().put("AGY_TTS_TEXT", chunkText);
                pb.environment().put("AGY_TTS_VOICE", voice);
                pb.environment().put("AGY_TTS_OUT", outMp3.getAbsolutePath());
                pb.redirectErrorStream(true);
                Process p = pb.start();
                synchronized (mpLock) {
                    if (generation.get() != gen) {
                        p.destroyForcibly();
                        return null;
                    }
                    activeEdgeProcess = p;
                }
                int rc = p.waitFor();
                synchronized (mpLock) {
                    if (activeEdgeProcess == p) activeEdgeProcess = null;
                }
                if (generation.get() != gen) {
                    outMp3.delete();
                    return null;
                }
                if (rc == 0 && outMp3.isFile() && outMp3.length() >= 256) {
                    return outMp3;
                }
                outMp3.delete();
                if (attempt == 0) {
                    try { Thread.sleep(250); } catch (InterruptedException ignored) {}
                }
            } catch (Exception e) {
                Log.w(TAG, "Edge-TTS synth error: " + e.getMessage());
                outMp3.delete();
            }
        }
        return null;
    }

    // --- Engine 3: Offline Android TTS (synthesizeToFile -> MediaPlayer for exact millisecond Pause/Resume) ---

    private boolean speakAndroid(final String clean, final String id, int startChunk) {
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

    private boolean speakAndroidInternal(final String text, final String msgId, int startChunk) {
        if (tts == null || text == null || text.trim().isEmpty()) return false;
        final int gen = generation.get();
        usingMediaPlayer = true;
        activeMsgId = msgId;
        speaking = true;
        paused = false;
        notifyWeb("playing", msgId);

        new Thread(new Runnable() {
            @Override
            public void run() {
                List<String> chunks = (text.length() <= 3500)
                        ? java.util.Collections.singletonList(text)
                        : splitChunks(text, 3000);
                File cacheDir = new File(appContext.getCacheDir(), "agy_tts");
                if (!cacheDir.exists()) cacheDir.mkdirs();

                for (int i = 0; i < chunks.size(); i++) {
                    if (generation.get() != gen) return;
                    while (paused && generation.get() == gen) {
                        try { Thread.sleep(150); } catch (InterruptedException ignored) { break; }
                    }
                    if (generation.get() != gen) return;

                    File outWav = new File(cacheDir, "android_" + gen + "_" + i + ".wav");
                    if (outWav.exists()) outWav.delete();
                    boolean synthOk = synthesizeAndroidToFileSync(chunks.get(i), outWav, gen);
                    if (generation.get() != gen) {
                        outWav.delete();
                        return;
                    }
                    if (!synthOk || !outWav.isFile() || outWav.length() < 256) {
                        outWav.delete();
                        // Direct fallback if device TTS engine rejects synthesizeToFile
                        usingMediaPlayer = false;
                        tts.setSpeechRate(speechRate);
                        tts.speak(chunks.get(i), TextToSpeech.QUEUE_FLUSH, null, "agy_fallback_" + gen);
                        return;
                    }
                    playAudioFileSync(outWav, gen);
                    outWav.delete();
                }
                if (generation.get() == gen) {
                    speaking = false;
                    paused = false;
                    activeMsgId = "";
                    notifyWeb("idle", "");
                }
            }
        }, "AgyAndroidTtsWav").start();
        return true;
    }

    private boolean synthesizeAndroidToFileSync(String chunk, File outWav, int gen) {
        if (tts == null) return false;
        final Object synthLock = new Object();
        final boolean[] done = new boolean[]{false};
        final boolean[] ok = new boolean[]{false};
        final String uttId = "agy_synth_" + gen + "_" + System.nanoTime();
        try {
            tts.setSpeechRate(1.0f);
            tts.setOnUtteranceProgressListener(new UtteranceProgressListener() {
                @Override
                public void onStart(String utteranceId) {}

                @Override
                public void onDone(String utteranceId) {
                    if (uttId.equals(utteranceId)) {
                        synchronized (synthLock) {
                            ok[0] = true;
                            done[0] = true;
                            synthLock.notifyAll();
                        }
                    }
                }

                @Override
                public void onError(String utteranceId) {
                    if (uttId.equals(utteranceId)) {
                        synchronized (synthLock) {
                            ok[0] = false;
                            done[0] = true;
                            synthLock.notifyAll();
                        }
                    }
                }
            });
            Bundle params = new Bundle();
            int res = tts.synthesizeToFile(chunk, params, outWav, uttId);
            if (res != TextToSpeech.SUCCESS) return false;
            long deadline = System.currentTimeMillis() + 15000;
            synchronized (synthLock) {
                while (!done[0] && generation.get() == gen && System.currentTimeMillis() < deadline) {
                    synthLock.wait(200);
                }
            }
            return ok[0];
        } catch (Exception e) {
            Log.w(TAG, "synthesizeToFile error: " + e.getMessage());
            return false;
        }
    }

    // --- Shared MediaPlayer playback with reliable non-deadlocking Pause/Resume ---

    private boolean playAudioFileSync(File audioFile, final int gen) {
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
            mp.setDataSource(audioFile.getAbsolutePath());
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
            synchronized (mpLock) {
                if (generation.get() != gen) {
                    mp.release();
                    return true;
                }
                mediaPlayer = mp;
            }
            if (!paused) {
                mp.start();
                try {
                    if (android.os.Build.VERSION.SDK_INT >= 23 && Math.abs(speechRate - 1.0f) > 0.02f && mp.isPlaying()) {
                        mp.setPlaybackParams(mp.getPlaybackParams().setSpeed(speechRate));
                    }
                } catch (Exception ignored) {}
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
            synchronized (mpLock) {
                if (mediaPlayer == mp) mediaPlayer = null;
            }
            if (mp != null) {
                try { if (mp.isPlaying()) mp.stop(); } catch (Exception ignored) {}
                try { mp.release(); } catch (Exception ignored) {}
            }
        }
    }

    private void stopPlaybackOnly() {
        pendingText = null;
        pendingMsgId = null;
        androidChunks.clear();
        androidChunkIndex = 0;
        synchronized (mpLock) {
            if (activeEdgeProcess != null) {
                try { activeEdgeProcess.destroyForcibly(); } catch (Exception ignored) {}
                activeEdgeProcess = null;
            }
            if (mediaPlayer != null) {
                try { if (mediaPlayer.isPlaying()) mediaPlayer.stop(); } catch (Exception ignored) {}
                try { mediaPlayer.release(); } catch (Exception ignored) {}
                mediaPlayer = null;
            }
        }
        if (tts != null) {
            try { tts.stop(); } catch (Exception ignored) {}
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

    private static List<String> splitChunksFastFirst(String text, int firstMaxLen, int restMaxLen) {
        List<String> out = new ArrayList<String>();
        String normalized = text.replace("\r\n", "\n").replaceAll("[ \\t]+", " ").trim();
        if (normalized.isEmpty()) return out;
        if (normalized.length() <= firstMaxLen) {
            out.add(normalized);
            return out;
        }
        int start = 0;
        int len = normalized.length();
        boolean first = true;
        while (start < len) {
            int maxLen = first ? firstMaxLen : restMaxLen;
            int end = Math.min(len, start + maxLen);
            if (end < len) {
                int cut = findBreak(normalized, start, end, first ? 40 : 120);
                if (cut > start) end = cut;
            }
            String part = normalized.substring(start, end).trim();
            if (!part.isEmpty()) out.add(part);
            start = end;
            first = false;
        }
        return out;
    }

    private static List<String> splitChunks(String text, int maxLen) {
        return splitChunksFastFirst(text, maxLen, maxLen);
    }

    private static int findBreak(String s, int start, int end, int minAhead) {
        for (int i = end - 1; i > start + minAhead; i--) {
            char c = s.charAt(i);
            if (c == '\n' || c == '.' || c == '!' || c == '?' || c == ';') {
                return i + 1;
            }
        }
        for (int i = end - 1; i > start + minAhead; i--) {
            if (s.charAt(i) == ' ' || s.charAt(i) == ',') {
                return i + 1;
            }
        }
        return end;
    }
}
