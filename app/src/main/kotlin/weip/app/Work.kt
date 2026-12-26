package weip.app

import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import java.io.File
import kotlin.concurrent.thread
import weip.AppError
import weip.Cancelled
import weip.Changer
import weip.Clock
import weip.Control
import weip.Home
import weip.Kind
import weip.Limits
import weip.Lookup
import weip.Message
import weip.Moved
import weip.NEXT_COUNT
import weip.Net
import weip.Pace
import weip.PublicLookup
import weip.Sessions
import weip.Text
import weip.Updates
import weip.answers
import weip.isNewer

enum class Tone { PLAIN, GOOD, WARN, BAD }

class Result(val message: Message, val tone: Tone, val ip: String? = null, val previous: String? = null)

/** What a job talks through. */
class Line(
    val net: Net,
    val lookup: Lookup,
    val own: String? = null, // this phone's address at home
    val gateway: String? = null, // where the Wi-Fi says that the router is
    val dns: (String) -> Boolean = { answers(it, net::datagram) }, // does this DNS server answer?
    val moved: () -> Moved? = { null }, // what this phone has moved over the Wi-Fi
    private val end: () -> Unit = {},
) : AutoCloseable {
    override fun close() = end()
}

/** The one job that may run at a time. It lives outside the screen, so turning the phone or
 * opening another app does not interrupt it. Everything here is read on the main thread. */
object Work {
    private val main = Handler(Looper.getMainLooper())
    private var pace = Pace()
    private var looking = false

    /** What a job works with. */
    private class Job(val app: Context, val net: Net, val changer: Changer, val control: Control)

    var busy = false
        private set
    var stoppable = false
        private set
    var result: Result? = null
        private set
    val lines = mutableListOf<Message>()

    /** Seconds until the next attempt, while a change waits. */
    var waiting: Int? = null
        private set

    /** The devices at home as they were last seen, and how the last job with them ended. */
    var home: Home? = null
    var homeResult: Result? = null
        private set

    /** Seconds until the devices are counted again. Replaced by the tests. */
    var nextCount = NEXT_COUNT

    var measuring = false
        private set

    private var counting: Thread? = null
    private var counted: Clock? = null // the router's time in the list that was counted twice

    /** Does the list wait for a second count? */
    val uncounted get() = !busy && home?.usage != null && home?.clock !== counted

    /** What `ask` has found, until the screen has shown it. */
    var answer: Any? = null

    /** The screen, while it can be seen. */
    var onChange: (() -> Unit)? = null

    /** Replaced by the tests. */
    var connect: (Context) -> Line = { context ->
        val wifi = WifiNet(context)
        Line(wifi, PublicLookup(fetch = PublicLookup.fetcher(wifi)), wifi.address, wifi.gateway, moved = { wifi.moved }, end = wifi::close)
    }

    fun link(context: Context, host: String, user: String, password: String) = start(context, false) {
        changer.link(host, user, password)
        Result(Message(Text.SETUP_DONE), Tone.GOOD)
    }

    fun check(context: Context) = start(context, false) {
        val health = changer.health()
        val ip = health.seen.ip
        val said = health.message
        // The rest needs a login, so it is left out while there is none or nobody answers.
        if (!health.router || !Vault(app).linked) return@start Result(said, if (health.seen.online) Tone.WARN else Tone.BAD, ip)
        say(said)
        val status = changer.status(health.seen)
        for (one in status.shown) {
            val text = if (one == status.active) Text.ACTIVE_CONNECTION else Text.CONNECTION
            say(Message(text, one.name, one.ipv4.ifEmpty { "-" }))
        }
        if (status.hidden > 0) say(Message(Text.CONNECTIONS_HIDDEN, status.hidden))
        val active = status.active
        val kind = when (active?.kind) {
            null -> Text.WAN_NONE
            Kind.CGNAT -> Text.KIND_CGNAT
            Kind.PRIVATE -> Text.KIND_PRIVATE
            else -> Text.KIND_PUBLIC
        }
        say(Message(kind))
        when {
            health.seen.warp || health.seen.online && ip == null -> Result(said, Tone.WARN)
            ip != null -> Result(said, Tone.GOOD, ip)
            control.isCut() -> Result(Message(Text.HEALTH_CUT), Tone.WARN)
            else -> Result(said, Tone.BAD)
        }
    }

    fun change(context: Context) = start(context, true) {
        val outcome = changer.change()
        val after = outcome.after
        when {
            outcome.changed -> Result(Message(outcome.reason, outcome.before, after!!), Tone.GOOD, after, outcome.before)
            after == null -> Result(Message(outcome.reason), Tone.WARN)
            else -> Result(Message(outcome.reason, after), Tone.WARN, after)
        }
    }

    /** Stopping it ends only the waiting for the router. */
    fun reboot(context: Context) = start(context, true) {
        val end = changer.reboot()
        Result(Message(end), if (end == Text.REBOOT_DONE) Tone.GOOD else Tone.WARN)
    }

    /** Something with the devices at home. `done` is what to say about it, besides the new list. */
    fun devices(context: Context, done: Text? = null, name: String = "", action: Control.() -> Home) =
        start(context, canStop = false, atHome = true) {
            val found = control.action()
            main.post { home = found }
            if (done != null) {
                Result(Message(done, name), Tone.GOOD)
            } else {
                Result(Message(Text.DEVICES_COUNT, found.rows.count { it.device.active }, found.rows.size), Tone.PLAIN)
            }
        }

    /** Counts again what goes through the network. Nothing on the screen waits for this, and after
     * a problem the list only does not say who uses the network. */
    fun count(context: Context) {
        val seen = home ?: return
        if (!uncounted || measuring) return
        counted = seen.clock
        measuring = true
        val app = context.applicationContext
        counting = thread {
            val found = try {
                connect(app).use { control(app, it, Pace(), Limits()) {}.measure(seen) }
            } catch (e: Exception) {
                null
            }
            main.post {
                measuring = false
                // Names may have changed since, and a newer list has its own numbers.
                if (found != null) home = home?.let { if (it.clock === seen.clock) it.copy(usage = found.usage, presence = found.presence) else it }
                onChange?.invoke()
            }
        }
    }

    private fun control(app: Context, line: Line, pace: Pace, limits: Limits, say: (Message) -> Unit) =
        Control(Sessions(Vault(app), line.net, limits, say = say), Shelf(app), line.own, pace, line.dns, line.moved)

    /** Reads a setting of the home, for a dialog that shows it. */
    fun ask(context: Context, question: Control.() -> Any) {
        val rows = home?.rows.orEmpty()
        start(context, canStop = false, atHome = true) {
            val found = control.question()
            main.post { answer = found }
            Result(Message(Text.DEVICES_COUNT, rows.count { it.device.active }, rows.size), Tone.PLAIN)
        }
    }

    /** Changes a setting of the home. */
    fun set(context: Context, done: Text, name: String = "", action: Control.() -> Unit) = start(context, canStop = false, atHome = true) {
        control.action()
        Result(Message(done, name), Tone.GOOD)
    }

    /** Says something about the devices without a job. */
    fun tell(message: Message, tone: Tone) {
        homeResult = Result(message, tone)
        onChange?.invoke()
    }

    /** Looks for a newer version, and when there is one, downloads it and has Android ask about it. */
    fun update(context: Context) = start(context, false) {
        say(Message(Text.UPDATE_CHECKING))
        val updates = Updates(net)
        val release = updates.newest()
        Settings(app).found(release?.version)
        if (release == null || !isNewer(release.version, BuildConfig.VERSION_NAME)) {
            Result(Message(Text.UPDATE_NONE, BuildConfig.VERSION_NAME), Tone.GOOD)
        } else {
            say(Message(Text.UPDATE_DOWNLOADING, release.version))
            val file = File(app.cacheDir, "update.apk")
            try {
                updates.download(release, file)
                Installer(app).run { check(file); install(file) }
            } finally {
                file.delete()
            }
            Result(Message(Text.UPDATE_CONFIRM, release.version), Tone.PLAIN)
        }
    }

    /** Once a day when the app is opened, without a word unless there is something new. */
    fun lookForUpdate(context: Context) {
        val app = context.applicationContext
        val settings = Settings(app)
        if (busy || looking || !settings.lookDue) return
        looking = true
        thread {
            try {
                settings.found(connect(app).use { Updates(it.net).newest() }?.version)
            } catch (e: Exception) {
                // No Wi-Fi or no internet. It is tried again when the app is next opened.
            }
            main.post {
                looking = false
                onChange?.invoke()
            }
        }
    }

    /** Looks whether the router is somewhere else than at `host`, without a login. `found` is only
     * called when it is, and nothing is done about it. */
    fun locate(context: Context, host: String, found: (String) -> Unit) {
        val app = context.applicationContext
        thread {
            val other = try {
                connect(app).use { Changer(Vault(app), it.net, it.lookup).elsewhere(host, it.gateway) }
            } catch (e: Exception) {
                null // no Wi-Fi: linking will say so
            }
            if (other != null) main.post { found(other) }
        }
    }

    fun stop() {
        stoppable = false
        pace.cancel()
        onChange?.invoke()
    }

    /** Forgets the last result, when it no longer describes the linked router. */
    fun clear() {
        home = null
        homeResult = null
        answer = null
        result = null
        lines.clear()
        onChange?.invoke()
    }

    /** For news that no job is waiting for. */
    fun show(news: Result) {
        if (busy) return
        result = news
        lines.clear()
        onChange?.invoke()
    }

    private fun start(context: Context, canStop: Boolean, atHome: Boolean = false, job: Job.() -> Result) {
        if (busy) return
        val app = context.applicationContext
        app.startService(Intent(app, WorkService::class.java))
        Notices(app).clear()
        val now = Pace()
        pace = now
        busy = true
        stoppable = canStop
        if (!atHome) {
            result = null
            lines.clear()
        }
        // The steps are for the main screen. The list of devices shows for itself what happened.
        val report: (Message) -> Unit = { if (!atHome) say(it) }
        onChange?.invoke()
        val before = counting
        thread {
            before?.join() // the router lets in one at a time
            val found = try {
                val limits = Limits(attempts = Settings(app).attempts)
                connect(app).use {
                    val changer = Changer(
                        Vault(app), it.net, it.lookup, limits, now, emit = report, record = History(app)::add, countdown = ::countDown,
                    )
                    Job(app, it.net, changer, control(app, it, now, limits, report)).job()
                }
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
                waiting = null
                if (atHome) {
                    homeResult = found
                } else {
                    result = found
                    lines.removeAll { it.text == found.message.text } // it is shown above them
                }
                app.stopService(Intent(app, WorkService::class.java))
                onChange?.invoke() ?: Notices(app).show(found, if (atHome) DevicesActivity::class.java else MainActivity::class.java)
            }
        }
    }

    private fun countDown(seconds: Int) {
        main.post {
            waiting = seconds.takeIf { it > 0 && busy }
            onChange?.invoke()
        }
    }

    private fun say(message: Message) {
        main.post {
            lines += message
            onChange?.invoke()
        }
    }
}

/** Tells Android that a job is running, so that it is not frozen when another app is opened. */
class WorkService : Service() {
    override fun onBind(intent: Intent?) = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForeground(Notices.WORKING, Notices(this).working())
        return START_NOT_STICKY
    }
}
