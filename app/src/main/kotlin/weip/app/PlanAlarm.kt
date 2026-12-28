package weip.app

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import weip.Agenda

/** Wakes the phone for the next cut that the user has planned, and for nothing else: without a plan
 * there is no alarm, and nothing of the app ever runs by itself. */
class PlanAlarm : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        // Android forgets alarms when the phone is turned off or the app is updated, and tells about that here.
        if (intent.action != DUE) return arm(context)
        val waiting = goAsync()
        Work.plans(context) { waiting?.finish() }
    }

    companion object {
        const val DUE = "weip.app.PLAN_DUE"
        private const val SOON = 3_000L // after a restart Android lets nothing begin at once, but an alarm may

        /** Replaced by the tests. */
        var ring = true

        /** Sets the one alarm for what comes next, at least `wait` milliseconds from now. */
        fun arm(context: Context, agenda: Agenda = PlanShelf(context).load(), wait: Long = SOON) {
            val call = PendingIntent.getBroadcast(
                context, 0, Intent(context, PlanAlarm::class.java).setAction(DUE), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            val alarms = context.getSystemService(AlarmManager::class.java)
            alarms.cancel(call)
            val now = System.currentTimeMillis()
            val at = maxOf((agenda.next(now / 1000) ?: return) * 1000, now + wait)
            if (!ring) return
            if (exact(context)) {
                alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, call)
            } else {
                alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, call) // some minutes late
            }
        }

        /** Does Android ring on time? Only Android 12 lets the user turn that off. */
        fun exact(context: Context) = Build.VERSION.SDK_INT < 31 || context.getSystemService(AlarmManager::class.java).canScheduleExactAlarms()
    }
}
