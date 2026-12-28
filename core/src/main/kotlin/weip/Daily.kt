package weip

import java.time.LocalDateTime
import java.time.temporal.ChronoUnit

private const val DAY = 24 * 60

/** Inside the name of a rule, where both programs find it. */
internal const val DAILY_WRITTEN = "[0-9]{4}-[0-9]{4}-[01]{7}"

/** Hours without internet that come back every week, such as 22:00 to 06:00. `start` and `end` are
 * minutes since midnight, and `days` says from Monday on whether they begin on that day.
 *
 * The router keeps one allowed period for each day of the week. So these hours must reach
 * midnight: what is left of each day is then one period. Hours in the middle of a day would leave
 * two. */
data class Daily(val start: Int, val end: Int, val days: List<Boolean> = List(7) { true }) {
    /** Does it fit in one rule? */
    val possible get() = start in 0 until DAY && end in 0 until LAST_MINUTE && days.size == 7 && days.any { it } &&
        start != end && (end < start || start == 0)

    /** Fine hours, but the router alone cannot keep them: they do not reach midnight. */
    val daytime get() = start in 1 until end && end < DAY && days.any { it }

    val everyDay get() = days.all { it }

    /** The allowed minutes of each day. */
    val week get() = List(7) { day ->
        if (start == 0) {
            (if (days[day]) end else 0)..LAST_MINUTE
        } else {
            (if (days[(day + 6) % 7]) end else 0)..(if (days[day]) start else LAST_MINUTE)
        }
    }

    fun offAt(moment: LocalDateTime): Boolean {
        val minute = moment.hour * 60 + moment.minute
        val day = moment.dayOfWeek.value - 1
        if (start == 0) return days[day] && minute < end
        return days[day] && minute >= start || days[(day + 6) % 7] && minute < end
    }

    /** Is there a whole minute between these moments that the hours do not cover? */
    fun leaves(start: LocalDateTime, end: LocalDateTime): Boolean =
        generateSequence(start.plusSeconds(59).truncatedTo(ChronoUnit.MINUTES)) { it.plusMinutes(1) }
            .takeWhile { !it.isAfter(end.minusMinutes(1)) }.any { !offAt(it) }

    /** The same hours on a clock that is this much ahead, perhaps on another day. */
    fun shifted(minutes: Int): Daily {
        val over = Math.floorDiv(start + minutes, DAY)
        return Daily(
            Math.floorMod(start + minutes, DAY), Math.floorMod(end + minutes, DAY), List(7) { days[Math.floorMod(it - over, 7)] },
        )
    }

    /** As in the name of a rule: "2200-0600-1111111". */
    val written get() = listOf(start, end).joinToString("-") { clockText(it).replace(":", "") } +
        days.joinToString("", "-") { if (it) "1" else "0" }

    companion object {
        /** What `written` made of it, or null. */
        fun read(written: String?): Daily? {
            if (written == null || !Regex(DAILY_WRITTEN).matches(written)) return null
            val (start, end, days) = written.split("-")
            val times = listOf(start, end).map { it.take(2).toInt() to it.drop(2).toInt() }
            if (times.any { (_, minute) -> minute > 59 }) return null
            val (from, to) = times.map { (hour, minute) -> hour * 60 + minute }
            return Daily(from, to, days.map { it == '1' }).takeIf { it.possible }
        }
    }
}

/** 22:00, not `format`, which can use other digits when the phone's language has them. */
fun clockText(minute: Int) = listOf(minute / 60, minute % 60).joinToString(":") { it.toString().padStart(2, '0') }

/** Allowed only when both weeks allow it. */
internal fun both(one: List<IntRange>, two: List<IntRange>) = one.zip(two) { a, b ->
    val first = maxOf(a.first, b.first)
    val last = minOf(a.last, b.last)
    if (first < last) first..last else NEVER
}
