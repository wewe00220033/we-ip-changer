package weip.app

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import weip.PlanNews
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

    val allowed get() = manager.areNotificationsEnabled()

    private fun build(channel: String, name: Int, importance: Int, text: String, screen: Class<*> = MainActivity::class.java): Notification {
        manager.createNotificationChannel(NotificationChannel(channel, words.getString(name), importance))
        val open = PendingIntent.getActivity(
            context, 0, Intent(context, screen), PendingIntent.FLAG_IMMUTABLE,
        )
        return Notification.Builder(context, channel).setSmallIcon(R.drawable.icon_small).setContentTitle(text)
            .setStyle(Notification.BigTextStyle().bigText(text)).setContentIntent(open).setAutoCancel(true).build()
    }

    companion object {
        const val WORKING = 1
        const val RESULT = 2
        const val REMINDER = 3
        const val PLAN = 4
        const val PLAN_PROBLEM = 5
    }
}
