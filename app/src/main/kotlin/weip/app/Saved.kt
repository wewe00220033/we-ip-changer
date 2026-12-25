package weip.app

import android.content.Context
import android.content.res.Configuration
import android.util.AtomicFile
import java.io.File
import java.io.IOException
import java.text.SimpleDateFormat
import java.time.LocalDateTime
import java.util.Date
import java.util.Locale
import weip.AppError
import weip.Book
import weip.Books
import weip.Limits
import weip.Outcome
import weip.Text
import weip.WifiList
import weip.WifiOpen
import weip.isNewer
import weip.toJson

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

    /** Which devices the list at home shows. */
    var devicesShown: String?
        get() = store.getString("devices_shown", null)
        set(value) = store.edit().putString("devices_shown", value).apply()

    /** Whether the user was already asked to allow notifications. Once is enough. */
    var askedNotices: Boolean
        get() = store.getBoolean("asked_notices", false)
        set(value) = store.edit().putBoolean("asked_notices", value).apply()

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
        val ATTEMPTS = listOf(1, 2, 3, 5, 8, 10) // not endless: the provider sees every reconnection
        private const val DAY = 24 * 60 * 60 * 1000L
    }
}

/** The names and protected devices. They stay on the phone. */
class Shelf(private val context: Context) : Books {
    private val file = AtomicFile(File(context.filesDir, "devices.json"))
    private val wifi = AtomicFile(File(context.filesDir, "wifi-lists.json"))
    private val open = AtomicFile(File(context.filesDir, "wifi-open.json"))

    override fun load() = if (file.baseFile.exists()) Book.of(String(file.readFully())) else Book()

    override fun save(book: Book) = write(file, book.toText())

    override fun keepWifi(lists: List<WifiList>) = write(
        wifi,
        toJson(lists.map { mapOf("id" to it.id, "band" to it.band, "enabled" to it.enabled, "policy" to it.policy, "macs" to it.macs) }),
    )

    override fun wifiOpen() = if (open.baseFile.exists()) WifiOpen.of(String(open.readFully())) else null

    override fun noteWifiOpen(open: WifiOpen) {
        if (open.lists.isEmpty()) this.open.delete() else write(this.open, open.toText())
        // One that is over has already been shown.
        Reminder.set(context, open.until?.takeIf { open.lists.isNotEmpty() && it.isAfter(LocalDateTime.now()) })
    }

    private fun write(target: AtomicFile, text: String) {
        val stream = target.startWrite()
        try {
            stream.write(text.toByteArray())
            target.finishWrite(stream)
        } catch (e: IOException) {
            target.failWrite(stream)
            throw AppError(Text.UNEXPECTED, e.javaClass.simpleName)
        }
    }
}

/** What happened to the address, newest first. It stays on the phone. */
class History(context: Context) {
    class Event(val time: String, val changed: Boolean, val before: String, val after: String)

    private val file = File(context.filesDir, "history.txt")

    fun add(outcome: Outcome) {
        val time = SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.ROOT).format(Date())
        val line = listOf(time, outcome.changed, outcome.before, outcome.after ?: "?").joinToString("\t")
        file.writeText((listOf(line) + lines()).take(100).joinToString("\n"))
    }

    fun clear() {
        file.delete()
    }

    fun read() = lines().map { it.split("\t") }.filter { it.size == 4 }
        .map { (time, changed, before, after) -> Event(time, changed == "true", before, after) }

    private fun lines() = if (file.exists()) file.readLines() else emptyList()
}
