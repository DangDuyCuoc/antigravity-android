package com.tinyasr.app;

import android.content.Context;

import java.io.BufferedInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.zip.GZIPInputStream;

public class ModelManager {
    public static final String BASE_URL = "https://huggingface.co/TelegramMessenger/TinyASR/resolve/main/models/";

    public static final String FILE_VAD = "silero_vad.onnx";
    public static final String URL_VAD = BASE_URL + "silero_vad.onnx.gz";

    public static final String FILE_PARA = "tinypar.tpar";
    public static final String URL_PARA = BASE_URL + "tinypar.tpar.gz";

    public static final String FILE_VI = "vi.tzf";
    public static final String URL_VI = BASE_URL + "vi.tzf.gz";

    public static final String FILE_EN = "en-ru-uk.tzf";
    public static final String URL_EN = BASE_URL + "en-ru-uk.tzf.gz";

    public interface ProgressCallback {
        void onProgress(String message, int percent);
    }

    private final File modelsDir;

    public ModelManager(Context context) {
        this.modelsDir = new File(context.getFilesDir(), "models");
        if (!modelsDir.exists()) {
            modelsDir.mkdirs();
        }
    }

    public File getVadFile() {
        return new File(modelsDir, FILE_VAD);
    }

    public File getParaFile() {
        return new File(modelsDir, FILE_PARA);
    }

    public File getAsrFile(String lang) {
        if ("en".equals(lang)) {
            return new File(modelsDir, FILE_EN);
        }
        return new File(modelsDir, FILE_VI);
    }

    public String getAsrUrl(String lang) {
        if ("en".equals(lang)) {
            return URL_EN;
        }
        return URL_VI;
    }

    public boolean isReady(String lang) {
        return getVadFile().exists() && getVadFile().length() > 100_000
                && getAsrFile(lang).exists() && getAsrFile(lang).length() > 1_000_000;
    }

    public void ensureModels(String lang, ProgressCallback cb) throws IOException {
        if (!getVadFile().exists() || getVadFile().length() < 100_000) {
            downloadAndGunzip(URL_VAD, getVadFile(), "Silero VAD (~2 MB)", cb);
        }
        if (!getParaFile().exists() || getParaFile().length() < 50_000) {
            try {
                downloadAndGunzip(URL_PARA, getParaFile(), "TinyPar (~0.7 MB)", cb);
            } catch (IOException ignored) {
                // Paragraph model is optional
            }
        }
        File asrFile = getAsrFile(lang);
        if (!asrFile.exists() || asrFile.length() < 1_000_000) {
            String label = "en".equals(lang) ? "Model Tiếng Anh (~32 MB)" : "Model Tiếng Việt (~30 MB)";
            downloadAndGunzip(getAsrUrl(lang), asrFile, label, cb);
        }
    }

    private void downloadAndGunzip(String urlStr, File target, String label, ProgressCallback cb) throws IOException {
        File gzTmp = new File(modelsDir, target.getName() + ".gz.tmp");
        File outTmp = new File(modelsDir, target.getName() + ".tmp");

        if (gzTmp.exists()) gzTmp.delete();
        if (outTmp.exists()) outTmp.delete();

        cb.onProgress("Đang kết nối tải " + label + "...", 0);

        HttpURLConnection conn = openWithRedirects(urlStr);
        try {
            int code = conn.getResponseCode();
            if (code != HttpURLConnection.HTTP_OK) {
                throw new IOException("HTTP " + code + " khi tải " + label);
            }
            long total = conn.getContentLengthLong();
            try (InputStream in = new BufferedInputStream(conn.getInputStream(), 65536);
                 FileOutputStream out = new FileOutputStream(gzTmp)) {
                byte[] buf = new byte[65536];
                long downloaded = 0;
                int n;
                int lastPct = -1;
                while ((n = in.read(buf)) != -1) {
                    out.write(buf, 0, n);
                    downloaded += n;
                    int pct = total > 0 ? (int) ((downloaded * 90L) / total) : 50;
                    if (pct != lastPct) {
                        lastPct = pct;
                        String mb = String.format("%.1f", downloaded / (1024.0 * 1024.0));
                        String totMb = total > 0 ? String.format("/%.1f MB", total / (1024.0 * 1024.0)) : " MB";
                        cb.onProgress("Đang tải " + label + " (" + mb + totMb + ")", pct);
                    }
                }
            }
        } finally {
            conn.disconnect();
        }

        cb.onProgress("Đang giải nén " + label + "...", 95);
        try (GZIPInputStream gis = new GZIPInputStream(new BufferedInputStream(new FileInputStream(gzTmp), 65536));
             FileOutputStream fos = new FileOutputStream(outTmp)) {
            byte[] buf = new byte[65536];
            int n;
            while ((n = gis.read(buf)) != -1) {
                fos.write(buf, 0, n);
            }
        } finally {
            gzTmp.delete();
        }

        if (target.exists()) target.delete();
        if (!outTmp.renameTo(target)) {
            outTmp.delete();
            throw new IOException("Không thể lưu file " + target.getName());
        }
        cb.onProgress("Hoàn tất " + label, 100);
    }

    private HttpURLConnection openWithRedirects(String urlStr) throws IOException {
        String current = urlStr;
        for (int i = 0; i < 8; i++) {
            HttpURLConnection conn = (HttpURLConnection) new URL(current).openConnection();
            conn.setInstanceFollowRedirects(false);
            conn.setConnectTimeout(15000);
            conn.setReadTimeout(30000);
            conn.setRequestProperty("User-Agent", "TinyASR-Android/1.0");
            int code = conn.getResponseCode();
            if (code == HttpURLConnection.HTTP_MOVED_PERM
                    || code == HttpURLConnection.HTTP_MOVED_TEMP
                    || code == HttpURLConnection.HTTP_SEE_OTHER
                    || code == 307 || code == 308) {
                String loc = conn.getHeaderField("Location");
                conn.disconnect();
                if (loc == null) throw new IOException("Redirect without Location");
                URL base = new URL(current);
                current = new URL(base, loc).toString();
            } else {
                return conn;
            }
        }
        throw new IOException("Too many redirects");
    }
}
