package weip.app

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import weip.AppError
import weip.PlanNews
import weip.PrayerNews
import weip.Soon
import weip.Text

/** What the phone shows while the app itself is not on the screen. */
class Notices(private val context: Context) {
    private val manager = context.getSystemService(NotificationManager::class.java)
    private val words = Settings(context).apply(context)

    /** Kept up while a job runs. */
    fun working() = build("work", R.string.working, NotificationManager.IMPORTANCE_LOW, words.getString(R.string.working))

    /** How it ended. Without the permission for notifications, Android just leaves it out. */
    fun show(result: Result, screen: Class<*> = MainActivity::class.java) {
        val text = words.words(result.message)
        manager.notify(RESULT, build("result", R.string.notices_results, NotificationManager.IMPORTANCE_DEFAULT, text, screen))
    }

    fun clear() = manager.cancel(RESULT)

    /** The time for an open Wi-Fi is over. */
    fun remind() = manager.notify(
        REMINDER,
        build("reminder", R.string.notices_reminders, NotificationManager.IMPORTANCE_HIGH, words.getString(R.string.wifi_reminder), DevicesActivity::class.java),
    )

    fun forgetReminder() = manager.cancel(REMINDER)

    /** About a cut that this phone was to begin. The beginning makes no sound, and a problem does. */
    fun plan(news: PlanNews) {
        val fine = news.text == Text.PLAN_CUT
        val (channel, name) = if (fine) "plans" to R.string.notices_plans else "plan_problems" to R.string.notices_plan_problems
        val importance = if (fine) NotificationManager.IMPORTANCE_LOW else NotificationManager.IMPORTANCE_DEFAULT
        manager.notify(if (fine) PLAN else PLAN_PROBLEM, build(channel, name, importance, words.words(news), DevicesActivity::class.java))
    }

    /** Cuts that begin in a moment, with a button to skip them. */
    fun soon(cuts: List<Soon>) {
        val now = System.currentTimeMillis() / 1000
        val book = PrayerShelf(context).load()
        val names = names(context)
        val start = cuts.minOf { it.cut.start }
        val text = cuts.joinToString("\n") { words.getString(R.string.prayer_soon_note, words.nameOf(it.cut), words.moment(book.place, it.cut.end, now), words.whom(it.plan, names)) }
        val keys = cuts.map { "${it.plan.id}/${it.cut.parts[0].key}" }.toTypedArray()
        val skip = PendingIntent.getBroadcast(
            context, 1, Intent(context, PlanAlarm::class.java).setAction(PlanAlarm.SKIP).putExtra(PlanAlarm.CUTS, keys),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val title = words.getString(R.string.prayer_soon_title, words.moment(book.place, start, now))
        manager.notify(
            SOON,
            builder("prayers", R.string.notices_prayers, NotificationManager.IMPORTANCE_HIGH, title, PrayerActivity::class.java).setContentText(text)
                .setStyle(Notification.BigTextStyle().bigText(text)).setTimeoutAfter(maxOf(start - now, 1) * 1000)
                .addAction(Notification.Action.Builder(null, words.getString(R.string.ui_prayer_skip), skip).build()).build(),
        )
    }

    fun forgetSoon() = manager.cancel(SOON)

    /** About a cut around a prayer. As with plans only a problem makes a sound. */
    fun prayer(news: PrayerNews) {
        val fine = news.text in setOf(Text.PRAYER_CUT, Text.PRAYER_FREED, Text.PRAYER_ASLEEP)
        val (channel, name) = if (fine) "plans" to R.string.notices_plans else "plan_problems" to R.string.notices_plan_problems
        val importance = if (fine) NotificationManager.IMPORTANCE_LOW else NotificationManager.IMPORTANCE_DEFAULT
        val text = words.words(news, PrayerShelf(context).load().place, System.currentTimeMillis() / 1000)
        manager.notify(if (fine) PRAYER else PRAYER_PROBLEM, build(channel, name, importance, text, PrayerActivity::class.java))
    }

    val allowed get() = manager.areNotificationsEnabled()

    private fun build(channel: String, name: Int, importance: Int, text: String, screen: Class<*> = MainActivity::class.java) =
        builder(channel, name, importance, text, screen).setStyle(Notification.BigTextStyle().bigText(text)).build()

    private fun builder(channel: String, name: Int, importance: Int, text: String, screen: Class<*>): Notification.Builder {
        manager.createNotificationChannel(NotificationChannel(channel, words.getString(name), importance))
        val open = PendingIntent.getActivity(
            context, 0, Intent(context, screen), PendingIntent.FLAG_IMMUTABLE,
        )
        return Notification.Builder(context, channel).setSmallIcon(R.drawable.icon_small).setContentTitle(text)
            .setContentIntent(open).setAutoCancel(true)
    }

    companion object {
        const val WORKING = 1
        const val RESULT = 2
        const val REMINDER = 3
        const val PLAN = 4
        const val PLAN_PROBLEM = 5
        const val SOON = 6
        const val PRAYER = 7
        const val PRAYER_PROBLEM = 8

        /** What the user and the devices themselves call each address. */
        fun names(context: Context): Map<String, String> = Work.home?.rows.orEmpty().associate { it.device.key to it.name } + try {
            Shelf(context).load().names
        } catch (e: AppError) {
            emptyMap()
        }
    }
}
