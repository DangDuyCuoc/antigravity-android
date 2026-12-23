package com.agy.gateway.handlers;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import android.util.Log;

import org.json.JSONObject;

/**
 * Handles native Android notifications (title, message, BigTextStyle, click-to-open,
 * official-style Finished/Needs-You channels, deterministic tag IDs, cancel).
 */
public final class NotificationHandler {

    private static final String TAG = "NotificationHandler";
    public static final String CHANNEL_TASKS = "agy_tasks";
    public static final String CHANNEL_ALERTS = "agy_alerts";
    public static final String CHANNEL_FINISHED = "agy_finished";
    public static final String CHANNEL_NEEDS_YOU = "agy_needs_you";

    // PendingIntent.FLAG_IMMUTABLE value (API 23+) kept numeric for API 28 compileSdk compatibility.
    private static final int FLAG_IMMUTABLE_COMPAT = 0x04000000;

    private final Context context;
    private final NotificationManager manager;

    public NotificationHandler(Context context) {
        this.context = context.getApplicationContext();
        this.manager = (NotificationManager) this.context.getSystemService(Context.NOTIFICATION_SERVICE);
        initChannels();
    }

    private void initChannels() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && manager != null) {
            NotificationChannel tasks = new NotificationChannel(
                    CHANNEL_TASKS, "Antigravity Tasks", NotificationManager.IMPORTANCE_DEFAULT);
            tasks.setDescription("Notifications for ongoing AI agent and environment tasks");
            manager.createNotificationChannel(tasks);

            NotificationChannel alerts = new NotificationChannel(
                    CHANNEL_ALERTS, "Antigravity Alerts", NotificationManager.IMPORTANCE_HIGH);
            alerts.setDescription("High-priority alerts and system warnings");
            manager.createNotificationChannel(alerts);

            NotificationChannel finished = new NotificationChannel(
                    CHANNEL_FINISHED, "Finished runs", NotificationManager.IMPORTANCE_HIGH);
            finished.setDescription("Notifications posted right after an AI response finishes");
            manager.createNotificationChannel(finished);

            NotificationChannel needsYou = new NotificationChannel(
                    CHANNEL_NEEDS_YOU, "Needs you", NotificationManager.IMPORTANCE_HIGH);
            needsYou.setDescription("Notifications when the agent needs your input or approval");
            manager.createNotificationChannel(needsYou);
        }
    }

    private PendingIntent buildLaunchIntent(int requestCode, String tag) {
        try {
            Intent launch = context.getPackageManager().getLaunchIntentForPackage(context.getPackageName());
            if (launch == null) {
                return null;
            }
            launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK
                    | Intent.FLAG_ACTIVITY_SINGLE_TOP
                    | Intent.FLAG_ACTIVITY_CLEAR_TOP);
            if (tag != null && !tag.isEmpty()) {
                launch.setData(android.net.Uri.parse("agy://notif/" + android.net.Uri.encode(tag)));
            }
            if (tag != null && tag.startsWith("free_ai:")) {
                launch.putExtra("agy_notif_target", "free");
                launch.putExtra("agy_notif_session", tag.substring("free_ai:".length()));
            } else if (tag != null && tag.startsWith("agy_chat:")) {
                launch.putExtra("agy_notif_target", "agy");
                launch.putExtra("agy_notif_session", tag.substring("agy_chat:".length()));
            } else if (tag != null && tag.startsWith("agy_need:")) {
                launch.putExtra("agy_notif_target", "agy");
                launch.putExtra("agy_notif_session", tag.substring("agy_need:".length()));
            } else {
                launch.putExtra("agy_notif_target", "agy");
            }
            int flags = PendingIntent.FLAG_UPDATE_CURRENT;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                flags |= FLAG_IMMUTABLE_COMPAT;
            }
            return PendingIntent.getActivity(context, requestCode, launch, flags);
        } catch (Exception e) {
            Log.w(TAG, "Failed to build launch PendingIntent: " + e.getMessage());
            return null;
        }
    }

    public JSONObject handle(JSONObject payload) {
        JSONObject resp = new JSONObject();
        try {
            String action = payload.optString("action", "post");
            String tag = payload.optString("tag", "agy_task");
            int id = payload.has("id") ? payload.optInt("id") : tag.hashCode();

            if ("cancel".equalsIgnoreCase(action)) {
                if (manager != null) {
                    manager.cancel(tag, id);
                }
                resp.put("ok", true);
                resp.put("cancelled", true);
                return resp;
            }

            String title = payload.optString("title", "Antigravity");
            String message = payload.optString("message", "");
            int progress = payload.optInt("progress", -1);
            boolean ongoing = payload.optBoolean("ongoing", false);
            String channel = payload.optString("channel", CHANNEL_TASKS);

            if (manager == null) {
                resp.put("ok", false);
                resp.put("error", "NotificationManager unavailable");
                return resp;
            }

            int icon = context.getResources().getIdentifier("ic_notification", "drawable", context.getPackageName());
            if (icon == 0) {
                icon = android.R.drawable.ic_dialog_info;
            }

            Notification.Builder builder = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                    ? new Notification.Builder(context, channel)
                    : new Notification.Builder(context);

            builder.setContentTitle(title)
                    .setContentText(message)
                    .setStyle(new Notification.BigTextStyle().bigText(message))
                    .setSmallIcon(icon)
                    .setOngoing(ongoing)
                    .setAutoCancel(!ongoing);

            PendingIntent contentIntent = buildLaunchIntent(id, tag);
            if (contentIntent != null) {
                builder.setContentIntent(contentIntent);
            }

            if (progress >= 0) {
                builder.setProgress(100, Math.min(100, Math.max(0, progress)), false);
            } else if ("indeterminate".equalsIgnoreCase(payload.optString("progress_mode"))) {
                builder.setProgress(0, 0, true);
            }

            manager.notify(tag, id, builder.build());

            resp.put("ok", true);
            resp.put("tag", tag);
            resp.put("id", id);
        } catch (Exception e) {
            Log.w(TAG, "Notification error: " + e.getMessage());
            try {
                resp.put("ok", false);
                resp.put("error", e.getMessage());
            } catch (Exception ignored) {}
        }
        return resp;
    }
}
