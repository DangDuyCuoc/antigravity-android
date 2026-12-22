package com.agy.ui.launcher;

import android.app.Activity;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.OpenableColumns;
import android.util.Log;
import android.webkit.MimeTypeMap;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;

/**
 * Lightweight entry activity for Android Share Sheet (ACTION_SEND / ACTION_SEND_MULTIPLE
 * for text, images, and any files) and floating text selection menu (ACTION_PROCESS_TEXT).
 * Copies shared media/files into /sdcard/Download/Antigravity_Shared and forwards paths + text
 * to MainActivity via PendingShareStore.
 */
public final class ShareReceiverActivity extends Activity {

    private static final String TAG = "ShareReceiverActivity";
    private static final long MAX_COPY_BYTES = 100L * 1024L * 1024L; // 100 MB safety cap

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        try {
            handleIncomingIntent(getIntent());
        } catch (Exception e) {
            Log.w(TAG, "Failed to handle incoming share intent: " + e.getMessage());
        }
        finish();
    }

    private void handleIncomingIntent(Intent intent) {
        if (intent == null) {
            return;
        }
        String action = intent.getAction();
        StringBuilder out = new StringBuilder();

        if (Intent.ACTION_SEND.equals(action)) {
            appendTextExtras(intent, out);
            Uri streamUri = intent.getParcelableExtra(Intent.EXTRA_STREAM);
            if (streamUri != null) {
                String saved = copyUriToSharedDir(streamUri);
                if (saved != null) {
                    if (out.length() > 0) out.append("\n");
                    out.append(saved);
                }
            }
        } else if (Intent.ACTION_SEND_MULTIPLE.equals(action)) {
            appendTextExtras(intent, out);
            ArrayList<Uri> uris = intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
            if (uris != null && !uris.isEmpty()) {
                List<String> savedPaths = new ArrayList<>();
                for (Uri uri : uris) {
                    if (uri == null) continue;
                    String saved = copyUriToSharedDir(uri);
                    if (saved != null) {
                        savedPaths.add(saved);
                    }
                }
                if (!savedPaths.isEmpty()) {
                    if (out.length() > 0) out.append("\n");
                    for (int i = 0; i < savedPaths.size(); i++) {
                        if (i > 0) out.append("\n");
                        out.append(savedPaths.get(i));
                    }
                }
            }
        } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M
                && Intent.ACTION_PROCESS_TEXT.equals(action)) {
            CharSequence seq = intent.getCharSequenceExtra(Intent.EXTRA_PROCESS_TEXT);
            if (seq != null && seq.length() > 0) {
                out.append(seq.toString().trim());
            }
        }

        String finalPayload = out.toString().trim();
        if (!finalPayload.isEmpty()) {
            PendingShareStore.put(finalPayload);
        }

        Intent launch = getPackageManager().getLaunchIntentForPackage(getPackageName());
        if (launch != null) {
            launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK
                    | Intent.FLAG_ACTIVITY_SINGLE_TOP
                    | Intent.FLAG_ACTIVITY_CLEAR_TOP);
            startActivity(launch);
        }
    }

    private void appendTextExtras(Intent intent, StringBuilder out) {
        String subject = intent.getStringExtra(Intent.EXTRA_SUBJECT);
        String text = intent.getStringExtra(Intent.EXTRA_TEXT);
        if (text != null && !text.trim().isEmpty()) {
            if (subject != null && !subject.trim().isEmpty() && !text.contains(subject.trim())) {
                out.append(subject.trim()).append("\n").append(text.trim());
            } else {
                out.append(text.trim());
            }
        } else if (subject != null && !subject.trim().isEmpty()) {
            out.append(subject.trim());
        }
    }

    private String copyUriToSharedDir(Uri uri) {
        try {
            File downloadDir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
            File sharedDir = new File(downloadDir, "Antigravity_Shared");
            if (!sharedDir.exists() && !sharedDir.mkdirs()) {
                sharedDir = new File(getFilesDir(), "shared_inbox");
                sharedDir.mkdirs();
            }

            String displayName = resolveDisplayName(uri);
            String safeName = sanitizeFileName(displayName);
            String stamp = new SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(new Date());
            File dest = new File(sharedDir, stamp + "_" + safeName);

            long total = 0;
            try (InputStream in = getContentResolver().openInputStream(uri);
                 FileOutputStream fos = new FileOutputStream(dest)) {
                if (in == null) return null;
                byte[] buf = new byte[16384];
                int n;
                while ((n = in.read(buf)) > 0) {
                    total += n;
                    if (total > MAX_COPY_BYTES) {
                        Log.w(TAG, "Shared file exceeded 100MB cap, truncating copy");
                        break;
                    }
                    fos.write(buf, 0, n);
                }
            }
            return dest.getAbsolutePath();
        } catch (Exception e) {
            Log.w(TAG, "Failed to copy shared URI " + uri + ": " + e.getMessage());
            return null;
        }
    }

    private String resolveDisplayName(Uri uri) {
        String name = null;
        if ("content".equalsIgnoreCase(uri.getScheme())) {
            Cursor c = null;
            try {
                c = getContentResolver().query(uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null);
                if (c != null && c.moveToFirst()) {
                    int idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                    if (idx >= 0) {
                        name = c.getString(idx);
                    }
                }
            } catch (Exception ignored) {
            } finally {
                if (c != null) c.close();
            }
        }
        if (name == null || name.trim().isEmpty()) {
            String last = uri.getLastPathSegment();
            if (last != null && !last.trim().isEmpty()) {
                int slash = last.lastIndexOf('/');
                name = slash >= 0 ? last.substring(slash + 1) : last;
            }
        }
        if (name == null || name.trim().isEmpty()) {
            name = "shared_file";
        }
        if (!name.contains(".")) {
            String mime = getContentResolver().getType(uri);
            String ext = mime != null ? MimeTypeMap.getSingleton().getExtensionFromMimeType(mime) : null;
            if (ext != null && !ext.isEmpty()) {
                name = name + "." + ext;
            }
        }
        return name;
    }

    private String sanitizeFileName(String raw) {
        String cleaned = raw.replaceAll("[^a-zA-Z0-9._-]", "_");
        if (cleaned.length() > 80) {
            cleaned = cleaned.substring(cleaned.length() - 80);
        }
        return cleaned.isEmpty() ? "file.bin" : cleaned;
    }
}
