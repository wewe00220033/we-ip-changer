package weip.app

import android.content.Context
import android.content.res.Configuration
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import weip.Outcome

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
        get() = store.getInt("attempts", ATTEMPTS.last()).coerceIn(ATTEMPTS.first(), ATTEMPTS.last())
        set(value) = store.edit().putInt("attempts", value).apply()

    /** `base` with the chosen language, direction and text size. */
    fun apply(base: Context): Context = base.createConfigurationContext(
        Configuration(base.resources.configuration).also {
            it.setLocale(Locale.forLanguageTag(language))
            it.fontScale *= textSize / 100f
        },
    )

    companion object {
        val LANGUAGES = mapOf("ar" to "العربية", "en" to "English")
        val TEXT_SIZES = listOf(85, 100, 115, 130, 150)
        val ATTEMPTS = listOf(1, 2, 3)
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

    fun read() = lines().map { it.split("\t") }.filter { it.size == 4 }
        .map { (time, changed, before, after) -> Event(time, changed == "true", before, after) }

    private fun lines() = if (file.exists()) file.readLines() else emptyList()
}
