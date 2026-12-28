package weip.app

import android.content.Context
import android.content.res.Configuration
import android.util.AtomicFile
import java.io.File
import java.io.IOException
import java.text.SimpleDateFormat
import java.time.LocalDate
import java.time.LocalDateTime
import java.util.Date
import java.util.Locale
import weip.Agenda
import weip.Agendas
import weip.AppError
import weip.Book
import weip.Books
import weip.Computer
import weip.Event
import weip.Limits
import weip.Outcome
import weip.PrayerBook
import weip.PrayerBooks
import weip.Text
import weip.WifiList
import weip.WifiOpen
import weip.edit
import weip.isNewer
import weip.readServers
import weip.since
import weip.toJson

/** Only what is neutral changes with it. A colour that says something is the same in all of them. */
enum class Theme(val label: Int, val style: Int) {
    NAVY(R.string.theme_navy, R.style.App),
    CHARCOAL(R.string.theme_charcoal, R.style.App_Charcoal),
    GREEN(R.string.theme_green, R.style.App_Green),
}

/** The user's choices. */
class Settings(context: Context) {
    private val store = context.getSharedPreferences("settings", Context.MODE_PRIVATE)

    var language: String
        get() = store.getString("language", null)?.takeIf { it in LANGUAGES } ?: LANGUAGES.keys.first()
        set(value) = store.edit().putString("language", value).apply()

    var textSize: Int
        get() = store.getInt("text_size", 100).coerceIn(TEXT_SIZES.first(), TEXT_SIZES.last())
        set(value) = store.edit().putInt("text_size", value).apply()

    var attempts: Int
        get() = store.getInt("attempts", Limits().attempts).coerceIn(ATTEMPTS.first(), ATTEMPTS.last())
        set(value) = store.edit().putInt("attempts", value).apply()

    /** Whether a change of the IP, which cuts the internet for everyone, waits for a yes. */
    var askChange: Boolean
        get() = store.getBoolean("ask_change", true)
        set(value) = store.edit().putBoolean("ask_change", value).apply()

    /** How long the history is kept. 0 has no limit. */
    var historyDays: Int
        get() = store.getInt("history_days", 0).coerceIn(0, HISTORY_DAYS.last())
        set(value) = store.edit().putInt("history_days", value).apply()

    /** Which devices the list at home shows. */
    var devicesShown: String?
        get() = store.getString("devices_shown", null)
        set(value) = store.edit().putString("devices_shown", value).apply()

    /** Whether the open list of devices is read again by itself, and after how many seconds. */
    var live: Boolean
        get() = store.getBoolean("live", true)
        set(value) = store.edit().putBoolean("live", value).apply()

    var liveSeconds: Int
        get() = store.getInt("live_seconds", 15).takeIf { it in LIVE_SECONDS } ?: 15
        set(value) = store.edit().putInt("live_seconds", value).apply()

    var look: Theme
        get() = Theme.entries.firstOrNull { it.name == store.getString("theme", null) } ?: Theme.NAVY
        set(value) = store.edit().putString("theme", value.name).apply()

    /** Whether the user was already asked to allow notifications. Once is enough. */
    var askedNotices: Boolean
        get() = store.getBoolean("asked_notices", false)
        set(value) = store.edit().putBoolean("asked_notices", value).apply()

    /** Where the page of the computer was that gave its names and plans, or null. */
    var computer: String?
        get() = store.getString("computer", null)
        set(value) = store.edit().putString("computer", value).apply()

    /** The computer that has the same cuts around the prayers, once the user has agreed to that. */
    val prayerComputer: Computer?
        get() = store.getString("prayer_computer", null)?.let { at -> store.getString("prayer_key", null)?.let { Computer(at, it) } }

    fun share(at: String?, key: String?) =
        store.edit().putString("prayer_computer", at).putString("prayer_key", key).remove("prayer_problem").putLong("prayer_met", 0).apply()

    /** Counts what the user has changed here. The computer does not know all of it while the two differ. */
    var prayerChanges: Int
        get() = store.getInt("prayer_changes", 0)
        set(value) = store.edit().putInt("prayer_changes", value).apply()

    val prayerWaits get() = prayerComputer != null && prayerChanges != store.getInt("prayer_sent", 0)

    /** When both last talked, in seconds since 1970, or 0, and whether the computer can cut anybody. */
    val prayerMet get() = store.getLong("prayer_met", 0)
    val prayerReady get() = store.getBoolean("prayer_ready", false)

    /** Why the last try did not work, or null. */
    val prayerProblem get() = Text.entries.firstOrNull { it.name == store.getString("prayer_problem", null) }

    /** `changes` is what `prayerChanges` was when it was sent. */
    fun met(ready: Boolean, changes: Int) = store.edit().putLong("prayer_met", System.currentTimeMillis() / 1000)
        .putBoolean("prayer_ready", ready).putInt("prayer_sent", changes).remove("prayer_problem").apply()

    fun notMet(problem: Text) = store.edit().putString("prayer_problem", problem.name).apply()

    /** Remembers what the last look for a new version found. */
    fun found(newest: String?) =
        store.edit().putString("newest", newest).putLong("looked_at", System.currentTimeMillis()).apply()

    val lookDue get() = System.currentTimeMillis() - store.getLong("looked_at", 0) !in 0 until DAY

    /** The version to offer. It disappears by itself once it is installed. */
    val update get() = store.getString("newest", null)?.takeIf { isNewer(it, BuildConfig.VERSION_NAME) }

    /** `base` with the chosen language, direction and text size. */
    fun apply(base: Context): Context = base.createConfigurationContext(
        Configuration(base.resources.configuration).also {
            it.setLocale(Locale.forLanguageTag(language))
            it.fontScale *= textSize / 100f
        },
    )

    companion object {
        val LANGUAGES = mapOf("ar" to "العربية", "en" to "English")
        val TEXT_SIZES = listOf(50, 55, 65, 75, 85, 100, 115, 130, 150)
        val ATTEMPTS = listOf(1, 2, 3, 4, 5, 8, 10) // not endless: the provider sees every reconnection
        val LIVE_SECONDS = listOf(10, 15, 30) // each look takes the router's only login for a moment
        val HISTORY_DAYS = listOf(0, 7, 30, 90, 365)
        private const val DAY = 24 * 60 * 60 * 1000L
    }
}

/** The names and protected devices. They stay on the phone. */
class Shelf(private val context: Context) : Books {
    private val file = AtomicFile(File(context.filesDir, "devices.json"))
    private val wifi = AtomicFile(File(context.filesDir, "wifi-lists.json"))
    private val open = AtomicFile(File(context.filesDir, "wifi-open.json"))
    private val dns = AtomicFile(File(context.filesDir, "dns-before.json"))
    private val traffic = AtomicFile(File(context.filesDir, "traffic.json"))
    private val presence = AtomicFile(File(context.filesDir, "presence.json"))
    private val hours = AtomicFile(File(context.filesDir, "hours.json"))

    override fun load() = read(file)?.let { Book.of(it) } ?: Book()

    override fun save(book: Book) = write(file, book.toText())

    override fun keepWifi(lists: List<WifiList>) = write(
        wifi,
        toJson(lists.map { mapOf("id" to it.id, "band" to it.band, "enabled" to it.enabled, "policy" to it.policy, "macs" to it.macs) }),
    )

    override fun wifiOpen() = read(open)?.let { WifiOpen.of(it) }

    override fun noteWifiOpen(open: WifiOpen) {
        if (open.lists.isEmpty()) synchronized(oneAtATime) { this.open.delete() } else write(this.open, open.toText())
        // One that is over has already been shown.
        Reminder.set(context, open.until?.takeIf { open.lists.isNotEmpty() && it.isAfter(LocalDateTime.now()) })
    }

    override fun dnsBefore() = read(dns)?.let { readServers(it) }

    override fun noteDnsBefore(servers: List<String>) = write(dns, toJson(servers))

    override fun traffic() = read(traffic)

    override fun noteTraffic(text: String) = write(traffic, text)

    override fun presence() = read(presence)

    override fun notePresence(text: String) = write(presence, text)

    override fun hours() = read(hours)

    override fun noteHours(text: String) = write(hours, text)
}

/** The cuts that this phone begins later. The alarm always follows what is saved. */
class PlanShelf(private val context: Context) : Agendas {
    private val file = AtomicFile(File(context.filesDir, "plans.json"))

    override fun load() = read(file)?.let { Agenda.of(it) } ?: Agenda()

    override fun save(agenda: Agenda) {
        write(file, agenda.toText())
        PlanAlarm.arm(context)
    }
}

/** The cuts around the prayers. Here, too, the alarm follows what is saved. */
class PrayerShelf(private val context: Context) : PrayerBooks {
    private val file = AtomicFile(File(context.filesDir, "prayers.json"))

    override fun load() = read(file)?.let { PrayerBook.of(it) } ?: PrayerBook()

    override fun save(book: PrayerBook) {
        write(file, book.toText())
        PlanAlarm.arm(context)
    }

    /** What the user does. The computer hears of it. */
    fun change(action: (PrayerBook) -> PrayerBook) {
        edit { action(it) }
        Settings(context).run { prayerChanges++ }
    }
}

/** An AtomicFile that is read while it is written forgets what is new, without a word. */
private val oneAtATime = Any()

private fun read(source: AtomicFile) = synchronized(oneAtATime) { if (source.baseFile.exists()) String(source.readFully()) else null }

private fun write(target: AtomicFile, text: String): Unit = synchronized(oneAtATime) {
    val stream = target.startWrite()
    try {
        stream.write(text.toByteArray())
        target.finishWrite(stream)
    } catch (e: IOException) {
        target.failWrite(stream)
        throw AppError(Text.UNEXPECTED, e.javaClass.simpleName)
    }
}

/** What happened to the address, newest first. It stays on the phone. */
class History(private val context: Context) {
    private val file = File(context.filesDir, "history.txt")

    fun add(outcome: Outcome) {
        val time = SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.ROOT).format(Date())
        val event = Event(time, outcome.before, outcome.after, outcome.tries, outcome.changed)
        val kept = (listOf(event) + read()).since(Settings(context).historyDays, LocalDate.now()).take(MOST)
        file.writeText(kept.joinToString("\n") { it.toLine() })
    }

    fun clear() {
        file.delete()
    }

    fun read() = if (file.exists()) file.readLines().mapNotNull(Event::of) else emptyList()

    private companion object {
        const val MOST = 500
    }
}
