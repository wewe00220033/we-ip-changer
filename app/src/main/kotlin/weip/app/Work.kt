package weip.app

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import kotlin.concurrent.thread
import weip.AppError
import weip.Cancelled
import weip.Changer
import weip.Kind
import weip.Limits
import weip.Lookup
import weip.Message
import weip.Net
import weip.Pace
import weip.PublicLookup
import weip.Text

enum class Tone { PLAIN, GOOD, WARN, BAD }

class Result(val message: Message, val tone: Tone, val ip: String? = null, val previous: String? = null)

/** What a job talks through. */
class Line(val net: Net, val lookup: Lookup, private val end: () -> Unit = {}) : AutoCloseable {
    override fun close() = end()
}

/** The one job that may run at a time. It lives outside the screen, so turning the phone or
 * opening another app does not interrupt it. Everything here is read on the main thread. */
object Work {
    private val main = Handler(Looper.getMainLooper())
    private var pace = Pace()

    var busy = false
        private set
    var stoppable = false
        private set
    var result: Result? = null
        private set
    val lines = mutableListOf<Message>()

    /** The screen, while there is one. */
    var onChange: () -> Unit = {}

    /** Replaced by the tests. */
    var connect: (Context) -> Line = { context ->
        val wifi = WifiNet(context)
        Line(wifi, PublicLookup(fetch = PublicLookup.fetcher(wifi)), wifi::close)
    }

    fun link(context: Context, host: String, user: String, password: String) = start(context, false) {
        it.link(host, user, password)
        Result(Message(Text.SETUP_DONE), Tone.GOOD)
    }

    fun check(context: Context) = start(context, false) { changer ->
        val status = changer.status()
        for (one in status.shown) {
            val text = if (one == status.active) Text.ACTIVE_CONNECTION else Text.CONNECTION
            say(Message(text, one.name, one.ipv4.ifEmpty { "-" }))
        }
        if (status.hidden > 0) say(Message(Text.CONNECTIONS_HIDDEN, status.hidden))
        val ip = status.public.ip
        when {
            status.public.warp -> Result(Message(Text.WARP_ON), Tone.WARN)
            status.active == null -> Result(Message(Text.WAN_NONE), Tone.BAD, ip)
            ip == null -> Result(Message(Text.IP_UNCONFIRMED), Tone.WARN)
            status.active!!.kind == Kind.CGNAT -> Result(Message(Text.KIND_CGNAT), Tone.WARN, ip)
            status.active!!.kind == Kind.PRIVATE -> Result(Message(Text.KIND_PRIVATE), Tone.WARN, ip)
            else -> Result(Message(Text.KIND_PUBLIC), Tone.GOOD, ip)
        }
    }

    fun change(context: Context) = start(context, true) {
        val outcome = it.change()
        History(context.applicationContext).add(outcome)
        val after = outcome.after
        when {
            outcome.changed -> Result(Message(outcome.reason, outcome.before, after!!), Tone.GOOD, after, outcome.before)
            after == null -> Result(Message(outcome.reason), Tone.WARN)
            else -> Result(Message(outcome.reason, after), Tone.WARN, after)
        }
    }

    fun reboot(context: Context) = start(context, false) {
        it.reboot()
        Result(Message(Text.REBOOTING), Tone.WARN)
    }

    fun stop() {
        stoppable = false
        pace.cancel()
        onChange()
    }

    /** Forgets the last result, when it no longer describes the linked router. */
    fun clear() {
        result = null
        lines.clear()
        onChange()
    }

    private fun start(context: Context, canStop: Boolean, job: (Changer) -> Result) {
        if (busy) return
        val app = context.applicationContext
        val now = Pace()
        pace = now
        busy = true
        stoppable = canStop
        result = null
        lines.clear()
        app.startService(Intent(app, WorkService::class.java))
        onChange()
        thread {
            val found = try {
                val limits = Limits(attempts = Settings(app).attempts)
                connect(app).use { job(Changer(Vault(app), it.net, it.lookup, limits, now, ::say)) }
            } catch (e: Cancelled) {
                Result(e.problem, Tone.WARN)
            } catch (e: AppError) {
                Result(e.problem, Tone.BAD)
            } catch (e: Exception) {
                Result(Message(Text.UNEXPECTED, e.javaClass.simpleName), Tone.BAD)
            }
            main.post {
                busy = false
                stoppable = false
                result = found
                lines.removeAll { it.text == found.message.text } // it is shown above them
                app.stopService(Intent(app, WorkService::class.java))
                onChange()
            }
        }
    }

    private fun say(message: Message) {
        main.post {
            lines += message
            onChange()
        }
    }
}

/** Tells Android that a job is running, so that it is not frozen when another app is opened. */
class WorkService : Service() {
    override fun onBind(intent: Intent?) = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val words = Settings(this).apply(this)
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL, words.getString(R.string.working), NotificationManager.IMPORTANCE_LOW),
        )
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE,
        )
        startForeground(
            1,
            Notification.Builder(this, CHANNEL).setSmallIcon(R.drawable.icon_front)
                .setContentTitle(words.getString(R.string.working)).setContentIntent(open).build(),
        )
        return START_NOT_STICKY
    }

    private companion object {
        const val CHANNEL = "work"
    }
}
