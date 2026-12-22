package com.agy.ui.launcher;

import java.util.concurrent.atomic.AtomicReference;

/**
 * Holds text received from Android Share Sheet (ACTION_SEND) or text selection
 * (ACTION_PROCESS_TEXT) until MainActivity delivers it to the WebView composer.
 */
public final class PendingShareStore {

    private static final AtomicReference<String> PENDING_TEXT = new AtomicReference<>(null);

    private PendingShareStore() {
    }

    public static void put(String text) {
        if (text != null && !text.trim().isEmpty()) {
            PENDING_TEXT.set(text.trim());
        }
    }

    public static String take() {
        return PENDING_TEXT.getAndSet(null);
    }

    public static boolean hasPending() {
        return PENDING_TEXT.get() != null;
    }
}
