package com.agy.ui.launcher;

import android.app.Activity;
import android.content.Intent;
import android.os.Build;
import android.os.Bundle;
import android.util.Log;

/**
 * Lightweight entry activity for Android Share Sheet (ACTION_SEND) and
 * floating text selection menu (ACTION_PROCESS_TEXT).
 * Captures the text, stores it in PendingShareStore, and brings Antigravity to front.
 */
public final class ShareReceiverActivity extends Activity {

    private static final String TAG = "ShareReceiverActivity";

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
        String extracted = null;

        if (Intent.ACTION_SEND.equals(action)) {
            String subject = intent.getStringExtra(Intent.EXTRA_SUBJECT);
            String text = intent.getStringExtra(Intent.EXTRA_TEXT);
            if (text != null && !text.trim().isEmpty()) {
                extracted = (subject != null && !subject.trim().isEmpty() && !text.contains(subject.trim()))
                        ? (subject.trim() + "\n" + text.trim())
                        : text.trim();
            } else if (subject != null && !subject.trim().isEmpty()) {
                extracted = subject.trim();
            }
        } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M
                && Intent.ACTION_PROCESS_TEXT.equals(action)) {
            CharSequence seq = intent.getCharSequenceExtra(Intent.EXTRA_PROCESS_TEXT);
            if (seq != null && seq.length() > 0) {
                extracted = seq.toString().trim();
            }
        }

        if (extracted != null && !extracted.isEmpty()) {
            PendingShareStore.put(extracted);
        }

        Intent launch = getPackageManager().getLaunchIntentForPackage(getPackageName());
        if (launch != null) {
            launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK
                    | Intent.FLAG_ACTIVITY_SINGLE_TOP
                    | Intent.FLAG_ACTIVITY_CLEAR_TOP);
            startActivity(launch);
        }
    }
}
