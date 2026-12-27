package weip

import java.time.Duration
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale

/** Devices on the home network, and router rules that keep them offline for a while.
 *
 * A router rule lists the times when a device IS allowed online, and it repeats every week. The
 * router follows it by itself, so a timed cut ends on time even when this phone is off. The rule
 * has to be deleted within a week after that, or the same hours would be cut again.
 *
 * The Windows program works with the same rules, by the same names. */

val MAX_CUT: Duration = Duration.ofDays(6) // a rule only knows days of the week

/** A longer cut is one without an end for the router, which says in its name when to end it. In its
 * last six days whoever looks first, this app or the Windows program, tells the router the hours. */
val LONGEST: Duration = Duration.ofDays(30)

internal const val LAST_MINUTE = 23 * 60 + 59 // the latest time that fits in a rule
val ALL_DAY = 0..LAST_MINUTE

/** One minute at 4 am. Whether a day without any allowed time means "never" or "always" is up to
 * the router, so every day of a rule has a time, and the shortest one stands for "never". */
val NEVER = 4 * 60..4 * 60 + 1

private val STAMP = DateTimeFormatter.ofPattern("uuuuMMddHHmm", Locale.ROOT)
private val RULE_NAME = Regex("weip-(?:(dev|home|guest)-(open|[0-9]{12})(?:-daily-($DAILY_WRITTEN))?|daily-($DAILY_WRITTEN))")
private val MAC = Regex("[0-9A-F]{12}")

/** Signs that nobody sees. Arabic chats and web pages put them around numbers to keep their order. */
private val MARKS = "\u200B\u200E\u200F\u202A\u202B\u202C\u202D\u202E\u2066\u2067\u2068\u2069\uFEFF".toSet()

/** The text as it looks. The joiners inside emoji and Persian words stay. */
fun unmarked(text: String?) = text.orEmpty().filterNot { it in MARKS }

/** The same address in one spelling, or "" when it is not one. */
fun macKey(mac: String?): String {
    val digits = unmarked(mac).filterNot { it.isWhitespace() || it in ":.-" }.uppercase(Locale.ROOT)
    return if (MAC.matches(digits)) digits.chunked(2).joinToString(":") else ""
}

private fun firstByte(key: String) = key.take(2).toInt(16)

/** False for addresses that mean several devices, or none. */
fun oneDevice(key: String) = key.isNotEmpty() && firstByte(key) and 1 == 0 && key != "00:00:00:00:00:00"

data class Device(
    val mac: String, // as the router writes it
    val name: String = "",
    val ip: String = "",
    val active: Boolean = false,
    val source: String = "", // "DHCP" or "Static"
    val port: String = "", // how it reaches the router: "SSID1", "LAN4"
    val host: String = "", // what the device calls itself
    val signal: Int? = null, // of its Wi-Fi in dBm, for one that is on the router's own
    val label: String = "", // the name that somebody gave it on the router, see `Labels.kt`
    val ruled: Boolean = false, // the router keeps the rule of this device together with that name
    val raw: Map<String, Any> = emptyMap(), // as the router sent it
) {
    val key = macKey(mac)

    /** By cable, or through another access point that hangs on this cable. */
    val wired get() = port.startsWith("LAN", ignoreCase = true)
    val wifi get() = port.startsWith("SSID", ignoreCase = true)

    /** Phones do this for privacy. Such an address can change, and a cut would not follow. */
    val madeUpMac get() = firstByte(key) and 2 != 0
}

/** The router's own time, which its rules follow. */
data class Clock(val now: LocalDateTime, val status: String) {
    /** A router that has not reached a time server yet starts years in the past. */
    val right get() = now.year >= 2026 && listOf("unsync", "error").none { status.startsWith(it, ignoreCase = true) }
}

/** What a rule of ours is for. */
enum class Use(val word: String) { DEVICE("dev"), HOME("home"), GUEST("guest"), DAILY("daily") }

/** `week` has the allowed minutes of the day from Monday to Sunday. */
data class Rule(val id: String, val name: String, val macs: List<String>, val week: List<IntRange?>, val enabled: Boolean = true) {
    private val parts = RULE_NAME.matchEntire(name)?.groupValues

    val keys = macs.map(::macKey).toSet()

    /** The hours of its devices that come back every week, on the router's clock. */
    val daily = parts?.let { Daily.read(it[3].ifEmpty { it[4] }) }

    /** Null for a rule that neither this app nor the Windows program made. */
    val use = parts?.let { found ->
        when {
            daily == null && (found[3] + found[4]).isNotEmpty() -> null // hours that neither would write
            found[4].isNotEmpty() -> Use.DAILY
            else -> Use.entries.first { it.word == found[1] }
        }
    }

    /** When it ends, on the router's clock. Null for one that lasts until it is removed. */
    val until: LocalDateTime? = parts?.get(2)?.takeIf { it.isNotEmpty() && it != "open" }?.let {
        try {
            LocalDateTime.parse(it, STAMP)
        } catch (e: java.time.DateTimeException) {
            throw AppError(Text.REPLY_UNREADABLE)
        }
    }

    /** When there are six days left of a cut that is longer than the router can count, on the
     * router's clock. Null when it knows the hours already. */
    val far: LocalDateTime? = until?.takeIf { use in listOf(Use.DEVICE, Use.HOME) && week.all { day -> day == NEVER } }
        ?.toLocalDate()?.minusDays(MAX_CUT.toDays())?.atStartOfDay()

    /** This rule with the hours of its end, once the router can follow them, or null. */
    fun closer(clock: Clock): Rule? {
        if (far == null || !clock.right || clock.now.isBefore(far) || ended(clock)) return null
        return cutRule(use!!, macs, clock.now, until, daily).copy(id = id).takeUnless(::sameAs)
    }

    fun ended(clock: Clock) = until != null && clock.right && !until.isAfter(clock.now)

    fun sameAs(other: Rule) =
        name == other.name && keys == other.keys && week == other.week && enabled == other.enabled
}

/** The addresses that one Wi-Fi network lets in, or keeps out, whatever the password. */
data class WifiList(val id: String, val band: String, val enabled: Boolean, val policy: Int, val macs: List<String>) {
    /** Is everyone who is not on it kept out? */
    val letsIn get() = enabled && policy == ONLY_THESE
    val keys = macs.map(::macKey).toSet()

    /** In the spelling that the list already uses. */
    fun plus(new: Collection<String>): WifiList {
        val small = macs.any { it != it.uppercase(Locale.ROOT) }
        return copy(macs = macs + new.filter { it !in keys }.map { if (small) it.lowercase(Locale.ROOT) else it })
    }

    fun minus(gone: Collection<String>) = copy(macs = macs.filter { macKey(it) !in gone })

    /** In use, or left alone so that everybody who has the password may join. */
    fun switched(on: Boolean) = copy(enabled = on, policy = ONLY_THESE)

    /** Is `now` what the router should make of this? While a list is not in use, it may forget who
     * was on it, so that is kept on this phone. */
    fun became(now: WifiList) =
        if (enabled || now.enabled) now.sameAs(this) else now.id == id && (now.macs.isEmpty() || now.keys == keys)

    fun sameAs(other: WifiList) =
        id == other.id && enabled == other.enabled && policy == other.policy && keys == other.keys

    companion object {
        const val ONLY_THESE = 1 // the router's page calls it "Only allow specific computers in the WLAN"
        const val MOST = 32
    }
}

private fun minuteOf(time: LocalDateTime) = time.hour * 60 + time.minute

/** The end of a cut in whole minutes, never earlier than asked, and at most six days on unless it is
 * one of the long ones. */
fun endOf(now: LocalDateTime, length: Duration): LocalDateTime {
    val exact = now.plus(length)
    var end = exact.truncatedTo(ChronoUnit.MINUTES)
    if (end != exact) end = end.plusMinutes(1)
    if (minuteOf(end) == LAST_MINUTE) end = end.plusMinutes(1) // nothing would be left of that day to allow
    if (length > MAX_CUT) return end
    val latest = now.toLocalDate().plusDays(MAX_CUT.toDays()).atTime(23, 58)
    return if (end.isAfter(latest)) latest else end
}

/** The week with `during` on every day from now until the day of `end`. */
private fun week(now: LocalDateTime, end: LocalDateTime, during: IntRange, after: IntRange, last: (Int) -> IntRange): List<IntRange> {
    val week = MutableList(7) { after }
    val first = now.toLocalDate()
    for (day in 0 until ChronoUnit.DAYS.between(first, end.toLocalDate())) {
        week[first.plusDays(day).dayOfWeek.value - 1] = during
    }
    val minute = minuteOf(end)
    if (minute > 0) week[end.dayOfWeek.value - 1] = last(minute)
    return week
}

/** Allowed times that keep a device offline from now until `end`, or always when it is null or
 * further away than a week can say. */
fun weekUntil(now: LocalDateTime, end: LocalDateTime?): List<IntRange> {
    val far = end == null || ChronoUnit.DAYS.between(now.toLocalDate(), end.toLocalDate()) > MAX_CUT.toDays()
    return if (far) List(7) { NEVER } else week(now, end!!, NEVER, ALL_DAY) { it..LAST_MINUTE }
}

/** The other way round: online from now until `end`, and offline after it. */
fun guestWeek(now: LocalDateTime, end: LocalDateTime): List<IntRange> = week(now, end, ALL_DAY, NEVER) { 0..it }

/** With the hours of its devices, which go on when the cut is over. */
fun cutRule(use: Use, macs: List<String>, now: LocalDateTime, end: LocalDateTime?, daily: Daily? = null): Rule {
    val name = "weip-${use.word}-${end?.format(STAMP) ?: "open"}"
    val week = if (use == Use.GUEST) guestWeek(now, end!!) else weekUntil(now, end)
    return if (daily == null) Rule("", name, macs, week) else Rule("", "$name-daily-${daily.written}", macs, both(week, daily.week))
}

fun dailyRule(macs: List<String>, daily: Daily) = Rule("", "weip-daily-${daily.written}", macs, daily.week)
