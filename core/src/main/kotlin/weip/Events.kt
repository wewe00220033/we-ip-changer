package weip

import java.time.LocalDate

/** How one reconnect ended. The names are also in the history file. */
enum class Try { CHANGED, SAME, CGNAT, UNCONFIRMED, FAILED }

/** One run to change the address. `time` looks like "2026-03-02 20:05". */
data class Event(val time: String, val before: String, val after: String?, val tries: List<Try>, val changed: Boolean) {
    fun toLine() = listOf(time, changed, before, after ?: "?", tries.joinToString(",") { it.name.lowercase() }).joinToString("\t")

    companion object {
        /** Null for a damaged line. Versions before 0.4.0 did not write the attempts. */
        fun of(line: String): Event? {
            val parts = line.split("\t")
            if (parts.size < 4) return null
            val tries = parts.getOrNull(4).orEmpty().split(",").mapNotNull { word -> Try.entries.firstOrNull { it.name.lowercase() == word } }
            return Event(parts[0], parts[2], parts[3].takeIf { it != "?" }, tries, parts[1] == "true")
        }
    }
}

/** Those of the last `days` days, today included. 0 means all of them. */
fun List<Event>.since(days: Int, today: LocalDate): List<Event> =
    if (days == 0) this else today.minusDays(days - 1L).toString().let { first -> filter { it.time >= first } }

/** For a spreadsheet, in the same columns as the Windows program. */
fun List<Event>.toCsv(label: (Event) -> String): String {
    val rows = listOf(listOf("time", "event", "before", "after", "attempts", "result", "each_attempt")) + map {
        val words = it.tries.map { one -> one.name.lowercase() }
        listOf(it.time, label(it), it.before, it.after.orEmpty(), if (words.isEmpty()) "" else "${words.size}", words.lastOrNull().orEmpty(), words.joinToString(" "))
    }
    fun cell(text: String) = if (text.any { it in ",\"\r\n" }) "\"${text.replace("\"", "\"\"")}\"" else text
    // The mark at the start is how a spreadsheet knows that this is not in an old Arabic code page.
    return "\uFEFF" + rows.joinToString("") { row -> row.joinToString(",", transform = ::cell) + "\r\n" }
}
