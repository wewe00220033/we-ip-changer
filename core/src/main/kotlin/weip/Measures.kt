package weip

import java.util.Locale
import kotlin.math.roundToLong

/** Times, speeds and sizes in a few Latin letters, such as 1h 25m, 1.2 Mb/s and -41 dBm.
 *
 * They look the same in every language. The marks around each keep its signs in order inside a
 * sentence that runs from right to left, and its spaces never end a line. */

/** The units of time, from old to fresh. */
enum class TimeUnit(val sign: String, val seconds: Long) {
    MONTHS("mo", 30 * 86_400L), DAYS("d", 86_400), HOURS("h", 3600), MINUTES("m", 60), SECONDS("s", 1);

    companion object {
        /** The largest one that fits. */
        fun of(seconds: Long) = entries.firstOrNull { seconds >= it.seconds } ?: SECONDS
    }
}

fun ltr(words: String) = "\u2066\u200e" + words.replace(' ', '\u00a0') + "\u2069"

/** How long ago, in one unit: 12s, 5m, 2h, 3d or 1mo. */
fun ageText(seconds: Long) = TimeUnit.of(seconds).let { ltr("${maxOf(seconds, 0) / it.seconds}${it.sign}") }

/** How long, in up to two units: 1h 25m. */
fun lastingText(seconds: Long): String {
    val first = TimeUnit.of(seconds)
    val left = maxOf(seconds, 0) % first.seconds
    val second = TimeUnit.entries.getOrNull(first.ordinal + 1)
    val rest = second?.let { left / it.seconds } ?: 0
    return ltr("${maxOf(seconds, 0) / first.seconds}${first.sign}" + if (rest > 0) " $rest${second!!.sign}" else "")
}

private fun one(value: Double) = String.format(Locale.ROOT, "%.1f", value)

/** From bytes in a second to what providers count in. */
fun speedText(speed: Double): String {
    val kilobits = speed * 8 / 1000
    return ltr(if (kilobits >= 1000) "${one(kilobits / 1000)} Mb/s" else "${kilobits.roundToLong()} Kb/s")
}

fun sizeText(bytes: Long): String {
    val millions = bytes / 1e6
    return ltr(
        when {
            millions < 1 -> "<1 MB"
            millions < 1000 -> "${millions.roundToLong()} MB"
            else -> "${one(millions / 1000)} GB"
        },
    )
}

fun signalText(dbm: Int) = ltr("$dbm dBm")

/** From one time of the day to another. */
fun hoursText(begin: String, end: String) = ltr("$begin → $end")
