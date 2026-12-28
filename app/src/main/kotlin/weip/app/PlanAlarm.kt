package weip.app

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import weip.AppError

/** Wakes the phone for the next cut that the user has planned, and for nothing else: without a plan
 * there is no alarm, and nothing of the app ever runs by itself. */
class PlanAlarm : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        // Android forgets alarms when the phone is turned off or the app is updated, and tells about that
        // here, as it does when the clock was set. What is due by then is done at once.
        if (intent.action == SKIP) skip(context, intent.getStringArrayExtra(CUTS)?.toList().orEmpty()) else if (intent.action != DUE) return arm(context)
        val waiting = goAsync()
        Work.plans(context) { waiting?.finish() }
    }

    /** From the notification before a cut. */
    private fun skip(context: Context, cuts: List<String>) {
        Notices(context).forgetSoon()
        try {
            PrayerShelf(context).change { book ->
                cuts.fold(book) { now, one -> now.skip(one.substringBefore("/"), one.substringAfter("/"), true, System.currentTimeMillis()) }
            }
        } catch (e: AppError) {
            // The screen would say the same: the phone is full.
        }
    }

    companion object {
        const val SKIP = "weip.app.PRAYER_SKIP"
        const val CUTS = "cuts"
        const val DUE = "weip.app.PLAN_DUE"
        private const val SOON = 3_000L // after a restart Android lets nothing begin at once, but an alarm may

        /** Replaced by the tests. */
        var ring = true

        /** Sets the one alarm for what comes next, at least `wait` milliseconds from now. */
        fun arm(context: Context, wait: Long = SOON) {
            val call = PendingIntent.getBroadcast(
                context, 0, Intent(context, PlanAlarm::class.java).setAction(DUE), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            val alarms = context.getSystemService(AlarmManager::class.java)
            alarms.cancel(call)
            val now = System.currentTimeMillis()
            val prayer = Work.nextPrayer(context, now / 1000)
            val next = listOfNotNull(PlanShelf(context).load().next(now / 1000), prayer).minOrNull() ?: return
            val at = maxOf(next * 1000, now + wait)
            if (!ring) return
            if (exact(context) && next == prayer) {
                // Like an alarm clock, which wakes a phone fully that has slept all night. Before fajr
                // the Wi-Fi would stay asleep otherwise. Android shows its sign for an alarm meanwhile.
                val open = PendingIntent.getActivity(context, 0, Intent(context, PrayerActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
                alarms.setAlarmClock(AlarmManager.AlarmClockInfo(at, open), call)
            } else if (exact(context)) {
                alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, call)
            } else {
                alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, call) // some minutes late
            }
        }

        /** Does Android ring on time? Only Android 12 lets the user turn that off. */
        fun exact(context: Context) = Build.VERSION.SDK_INT < 31 || context.getSystemService(AlarmManager::class.java).canScheduleExactAlarms()
    }
}
