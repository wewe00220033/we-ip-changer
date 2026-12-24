package weip.app

import android.annotation.SuppressLint
import android.app.PendingIntent
import android.content.Intent
import android.os.Build
import android.os.SystemClock
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService

/** The button in Android's quick settings: one tap opens the app and starts a change.
 *
 * It goes through the screen because Android may forbid work that starts behind it, and a change
 * that is cut off in the middle would leave the router logged in. */
class ChangeTile : TileService() {
    override fun onStartListening() {
        qsTile?.run {
            label = Settings(this@ChangeTile).apply(this@ChangeTile).getString(R.string.change)
            state = if (Work.busy) Tile.STATE_ACTIVE else Tile.STATE_INACTIVE
            updateTile()
        }
    }

    @SuppressLint("StartActivityAndCollapseDeprecated")
    override fun onClick() {
        tappedAt = SystemClock.elapsedRealtime()
        val open = Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        if (Build.VERSION.SDK_INT >= 34) {
            startActivityAndCollapse(PendingIntent.getActivity(this, 1, open, PendingIntent.FLAG_IMMUTABLE))
        } else {
            @Suppress("DEPRECATION")
            startActivityAndCollapse(open)
        }
    }

    companion object {
        private const val VALID = 60_000L
        private var tappedAt: Long? = null

        /** True once after a tap. It is kept in here and not in the intent, which another app
         * could imitate, and it expires, in case the phone was never unlocked. */
        fun take(): Boolean {
            val at = tappedAt ?: return false
            tappedAt = null
            return SystemClock.elapsedRealtime() - at < VALID
        }
    }
}
