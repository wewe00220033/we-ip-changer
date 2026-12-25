package weip.app

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import java.time.LocalDateTime
import java.time.ZoneId

/** Says that the time for an open Wi-Fi is over. The router has no timer for that, and the phone
 * may be away from home by then, so the user goes back to the list with a tap in the app. */
class Reminder : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val until = Shelf(context).wifiOpen()?.until ?: return
        // Android forgets the alarm when the phone is turned off, and calls here after it is on again.
        if (until.isAfter(LocalDateTime.now())) set(context, until) else Notices(context).remind()
    }

    companion object {
        /** Null for none. Android may show it some minutes late, to save power. */
        fun set(context: Context, until: LocalDateTime?) {
            val call = PendingIntent.getBroadcast(
                context, 0, Intent(context, Reminder::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            val alarms = context.getSystemService(AlarmManager::class.java)
            alarms.cancel(call)
            Notices(context).forgetReminder()
            // A second late rather than early, or it would be set again.
            val at = until?.plusSeconds(1)?.atZone(ZoneId.systemDefault())?.toInstant()?.toEpochMilli() ?: return
            alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, call)
        }
    }
}
