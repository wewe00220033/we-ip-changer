package weip.app

import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import java.io.File
import java.time.LocalTime
import kotlin.concurrent.thread
import weip.AppError
import weip.Cancelled
import weip.Changer
import weip.Clock
import weip.Control
import weip.Done
import weip.Home
import weip.Kind
import weip.Limits
import weip.Lookup
import weip.Message
import weip.Moved
import weip.NEXT_COUNT
import weip.Net
import weip.Pace
import weip.PlanNews
import weip.PlanRunner
import weip.PrayerNews
import weip.PrayerRunner
import weip.PublicLookup
import weip.Sessions
import weip.Text
import weip.Updates
import weip.Wish
import weip.answers
import weip.edit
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

    /** Problems of a moment. A wrong password is not one: the router locks after a few. */
    private val PASSING = setOf(
        Text.NO_WIFI, Text.ROUTER_UNREACHABLE, Text.LOGIN_DUPLICATE, Text.LOGIN_CROWDED, Text.SESSION_EXPIRED, Text.REPLY_UNREADABLE,
    )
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

    /** Something is asked that nobody pressed a button for. */
    var measuring = false
        private set

    /** When the list was last read, and whether the router did not answer since then. */
    var looked: LocalTime? = null
        private set
    var unanswered = false
        private set

    /** After a problem that would only come again the list is not read by itself any more, until
     * the user asks for it. */
    var halted = false
        private set

    private var counting: Thread? = null
    private var aside = Pace() // of what is asked meanwhile
    private var rested = 0L // when the router was last left alone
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
            main.post {
                home = found
                looked = LocalTime.now()
                unanswered = false
                halted = false
            }
            if (done != null) Result(Message(done, name), Tone.GOOD) else count(found)
        }

    private fun count(home: Home) = Result(Message(Text.DEVICES_COUNT, home.rows.count { it.device.active }, home.rows.size), Tone.PLAIN)

    /** Counts again what goes through the network. Nothing on the screen waits for this, and after
     * a problem the list only does not say who uses the network. */
    fun count(context: Context) {
        if (!uncounted || measuring) return
        counted = home?.clock
        lookAside(context, { measure(it) }) { found, _ ->
            if (found != null) home = home?.copy(usage = found.usage, presence = found.presence) // names may have changed since
        }
    }

    /** Reads the list again without a button being pressed. */
    fun follow(context: Context) {
        val app = context.applicationContext
        lookAside(context, { follow(it) }) { found, problem ->
            when {
                found != null -> {
                    home = try {
                        found.with(Shelf(app).load()) // a name may have changed since
                    } catch (e: AppError) {
                        found
                    }
                    if (found.usage?.now != null) counted = found.clock
                    if (homeResult?.message?.text == Text.DEVICES_COUNT) homeResult = count(found)
                    looked = LocalTime.now()
                    unanswered = false
                }
                problem?.text == Text.CANCELLED -> {}
                problem?.text in PASSING -> unanswered = true
                else -> {
                    halted = true
                    homeResult = Result(problem!!, Tone.BAD)
                }
            }
        }
    }

    /** `read` in a thread of its own, while every button stays usable. A job that begins meanwhile
     * comes first. */
    private fun lookAside(context: Context, read: Control.(Home) -> Home, done: (Home?, Message?) -> Unit) {
        val seen = home ?: return
        if (busy || measuring) return
        measuring = true
        val app = context.applicationContext
        val now = Pace()
        aside = now
        counting = thread {
            var found: Home? = null
            var problem: Message? = null
            try {
                found = connect(app).use { control(app, it, now, Limits()) {}.read(seen) }
            } catch (e: AppError) {
                problem = e.problem
            } catch (e: Exception) {
                problem = Message(Text.UNEXPECTED, e.javaClass.simpleName)
            }
            main.post {
                measuring = false
                rested = SystemClock.elapsedRealtime()
                if (home?.clock === seen.clock) done(found, problem) // a newer list has its own numbers
                onChange?.invoke()
            }
        }
    }

    /** Milliseconds until the router was left alone for so many seconds. */
    fun restLeft(seconds: Int) = maxOf(rested + seconds * 1000L - SystemClock.elapsedRealtime(), 0)

    /** Nobody sees the list any more. */
    fun leaveAlone() = aside.cancel()

    /** The user wants the list to be read by itself again. */
    fun goOn() {
        halted = false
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
        looked = null
        unanswered = false
        halted = false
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
        aside.cancel()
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
                rested = SystemClock.elapsedRealtime()
                stoppable = false
                waiting = null
                if (atHome) {
                    homeResult = found
                } else {
                    result = found
                    lines.removeAll { it.text == found.message.text } // it is shown above them
                }
                endService(app)
                onChange?.invoke() ?: Notices(app).show(found, if (atHome) DevicesActivity::class.java else MainActivity::class.java)
            }
        }
    }

    private fun prayers(app: Context, cut: (List<Wish>, List<Pair<List<String>, Long>>) -> Pair<List<Done>, Home> = { _, _ -> throw AppError(Text.NO_WIFI) }): PrayerRunner {
        val settings = Settings(app)
        // While the last talk with the computer went well, it gets a moment to come first.
        val both = settings.prayerComputer != null && settings.prayerProblem == null && settings.prayerReady
        return PrayerRunner(PrayerShelf(app), { System.currentTimeMillis() / 1000 }, { both }, cut)
    }

    /** When an alarm has to ring for the prayers. While the computer lacks a change, it should hear of
     * it at the latest when the next cut would begin there. */
    fun nextPrayer(context: Context, now: Long): Long? {
        val change = if (Settings(context).prayerWaits) PrayerShelf(context).load().nextStart(now) else null
        return listOfNotNull(prayers(context).next(now), change).minOrNull()
    }

    private fun announce(app: Context) = try {
        prayers(app).announce().let { if (it.isNotEmpty()) Notices(app).soon(it) }
    } catch (e: AppError) {
        // It cannot be saved that it was said, so it would be said again and again.
    }

    /** What was changed here or there is the same on both afterwards. That the computer does not
     * answer is no reason to stop: it is noted, and the screen says it. */
    private fun meet(app: Context, net: Net?) {
        val settings = Settings(app)
        val computer = settings.prayerComputer ?: return
        val changes = settings.prayerChanges
        try {
            val answer = computer.together(PrayerShelf(app).load(), net ?: throw AppError(Text.COMPUTER_SILENT))
            PrayerShelf(app).edit { it.merge(answer.book, prefer = true) }
            settings.met(answer.ready, changes)
        } catch (e: AppError) {
            settings.notMet(e.problem.text)
        }
    }

    /** Everything about the prayers in one go. `show` gets the devices as they are afterwards. */
    private fun pray(app: Context, pace: Pace, hand: Boolean, show: (Home) -> Unit): List<PrayerNews> {
        var why: AppError? = null
        val line = try {
            connect(app)
        } catch (e: AppError) {
            why = e
            null
        } catch (e: Exception) {
            why = AppError(Text.UNEXPECTED, e.javaClass.simpleName)
            null
        }
        try {
            meet(app, line?.net)
            return prayers(app) { wishes, free ->
                try {
                    control(app, line ?: throw why!!, pace, Limits()) {}.cutBatch(wishes, free).also { show(it.second) }
                } catch (e: AppError) {
                    throw e
                } catch (e: Exception) {
                    throw AppError(Text.UNEXPECTED, e.javaClass.simpleName)
                }
            }.run(hand)
        } finally {
            line?.close()
        }
    }

    /** What the user reads after a change by hand. */
    private fun summary(app: Context, news: List<PrayerNews>, found: Home?): Result {
        val now = System.currentTimeMillis() / 1000
        val words = Settings(app).apply(app)
        val one = news.firstOrNull { it.problem != null } ?: news.firstOrNull { it.text == Text.PRAYER_GUARDED } ?: news.firstOrNull { it.text == Text.PRAYER_CUT } ?: news.firstOrNull()
        val still = found?.rows.orEmpty().filter { it.resting && it.cut == null }.map { it.name }.distinct()
        fun said(tone: Tone, vararg args: String) = Result(Message(one!!.text, *args), tone)
        return when {
            one == null -> Result(Message(Text.PRAYER_SAVED), Tone.GOOD)
            one.problem != null -> said(Tone.BAD, words.words(one.problem!!))
            one.text == Text.PRAYER_FREED && still.isNotEmpty() -> Result(Message(Text.PRAYER_STILL_HOURS, still.joinToString(words.getString(R.string.comma))), Tone.WARN)
            one.names.isEmpty() -> said(Tone.GOOD)
            else -> said(
                if (one.text == Text.PRAYER_GUARDED) Tone.WARN else Tone.GOOD,
                words.moment(PrayerShelf(app).load().place, one.until, now), one.names.joinToString(words.getString(R.string.comma)),
            )
        }
    }

    /** Carries out the cuts that are due now. An alarm calls this, so there may be no screen at all.
     * With `hand` the user has just changed something about the prayers, and waits for it.
     * `say` is for when nothing had to be done.
     * `done` is called when Android may let the phone sleep again. */
    fun plans(context: Context, hand: Boolean = false, say: Boolean = true, done: () -> Unit = {}) {
        val app = context.applicationContext
        if (busy) {
            PlanAlarm.arm(app, wait = 30_000)
            return done()
        }
        announce(app)
        val settings = Settings(app)
        val prayers = prayers(app).waits(hand) || settings.prayerComputer != null && (hand || settings.prayerWaits)
        if (!prayers && PlanShelf(app).load().plans.isEmpty()) {
            PlanAlarm.arm(app)
            if (hand && say) tell(Message(Text.PRAYER_SAVED), Tone.GOOD)
            return done()
        }
        val awake = app.getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "weip:plan")
        awake.setReferenceCounted(false)
        awake.acquire(5 * 60_000L)
        try {
            app.startForegroundService(Intent(app, WorkService::class.java))
        } catch (e: IllegalStateException) {
            // Without exact alarms Android 12 does not allow it. The receiver has some seconds, too.
        }
        val now = Pace()
        pace = now
        busy = true
        onChange?.invoke()
        aside.cancel()
        val before = counting
        thread {
            before?.join()
            var pause = 3_000L
            val news = try {
                runner(app, now).run()
            } catch (e: AppError) { // the plans cannot be saved, so do not try it all the time
                pause = 15 * 60_000L
                listOf(PlanNews(Text.PLAN_PROBLEM, problem = e.problem))
            }
            var found: Home? = null
            val more = if (!prayers) emptyList() else try {
                pray(app, now, hand) { found = it }
            } catch (e: AppError) {
                pause = 15 * 60_000L
                listOf(PrayerNews(Text.PRAYER_PROBLEM, problem = e.problem))
            }
            main.post {
                busy = false
                rested = SystemClock.elapsedRealtime()
                endService(app)
                Notices(app).run {
                    news.forEach(::plan)
                    if (!hand || onChange == null) more.forEach(::prayer)
                }
                found?.let {
                    home = it
                    looked = LocalTime.now()
                }
                if (hand && (say || more.isNotEmpty())) homeResult = summary(app, more, found)
                PlanAlarm.arm(app, wait = pause)
                onChange?.invoke()
                awake.release()
                done()
            }
        }
    }

    private fun runner(app: Context, pace: Pace): PlanRunner {
        fun <T> ask(action: Control.() -> T): T = try {
            connect(app).use { control(app, it, pace, Limits()) {}.action() }
        } catch (e: AppError) {
            throw e
        } catch (e: Exception) {
            throw AppError(Text.UNEXPECTED, e.javaClass.simpleName)
        }
        return PlanRunner(
            PlanShelf(app), { System.currentTimeMillis() / 1000 },
            cut = { plan, until -> ask { cutUntil(plan.keys, until, plan.person, plan.sure) } },
            end = { plan, until -> ask { endPlanned(plan.keys, until, plan.person) } },
        )
    }

    /** One that has not begun yet ends itself as soon as it has: Android insists on the beginning. */
    private fun endService(app: Context) {
        if (WorkService.up) app.stopService(Intent(app, WorkService::class.java))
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
        up = true
        if (!Work.busy) stopSelf()
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        up = false
    }

    companion object {
        var up = false
            private set
    }
}
