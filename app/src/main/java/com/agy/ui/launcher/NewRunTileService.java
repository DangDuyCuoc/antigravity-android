package com.agy.ui.launcher;

import android.content.Intent;
import android.os.Build;
import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;
import android.util.Log;

/**
 * Quick Settings Tile (API 24+) to launch Antigravity directly from the Android status bar.
 */
public final class NewRunTileService extends TileService {

    private static final String TAG = "NewRunTileService";

    @Override
    public void onStartListening() {
        super.onStartListening();
        Tile tile = getQsTile();
        if (tile != null) {
            tile.setState(Tile.STATE_INACTIVE);
            tile.setLabel("Antigravity");
            tile.updateTile();
        }
    }

    @Override
    public void onClick() {
        super.onClick();
        try {
            Intent launch = getPackageManager().getLaunchIntentForPackage(getPackageName());
            if (launch != null) {
                launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK
                        | Intent.FLAG_ACTIVITY_SINGLE_TOP
                        | Intent.FLAG_ACTIVITY_CLEAR_TOP);
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
                    startActivityAndCollapse(launch);
                } else {
                    startActivity(launch);
                }
            }
        } catch (Exception e) {
            Log.w(TAG, "Quick Settings tile launch failed: " + e.getMessage());
        }
    }
}
