package weip

import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneId
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/** When each device was at home, as far as anybody has seen it.
 *
 * There are two sources, and nothing runs for them while the app is closed:
 * - The router keeps a log by itself, day and night. It says when a device joined or left the
 *   router's own Wi-Fi, but nothing about cables or a second access point. It has room for some
 *   hours, so every look takes what is new and adds it to what is kept here.
 * - Whenever the list is open, each device is seen online or away, and busy where that is certain.
 *
 * What neither of them covers stays unknown, and is shown as that. The Windows program works the same. */

private const val BLIP = 120L // seconds. Phones leave the Wi-Fi for some seconds every few minutes, all day long
private const val TOGETHER = 120L // looks that follow each other so closely are one
private const val DAYS_KEPT = 31 * 86_400L
private const val MOST = 300 // times that are kept for one device, for each source
private val UNSET = Duration.ofDays(366) // a line that is older than this is from before the clock was set

/** A line of the router's log on its own clock. Without a `key` it is about something else. */
data class LogLine(val at: LocalDateTime, val key: String? = null, val joined: Boolean = false)

/** Seconds since 1970, as everything here. */
data class Visit(val from: Long, val to: Long)

enum class Sight { AWAY, ONLINE, BUSY }

data class Sighting(val from: Long, val to: Long, val sight: Sight)

/** What a log says: the times that it covers, and for each address when it was there. */
class Log(val covered: List<Visit>, val there: Map<String, List<Visit>>)

/** `joined` is null for a time that nobody knows about. */
data class Stay(val from: Long, val to: Long, val joined: Boolean?)

enum class Hint { BUSY, AMONG, IDLE, MAYBE, ON, OVER, HERE, LEFT, LAST }

/** One thing to know about a device at first sight: `value` is a speed for `BUSY`, and otherwise how
 * many seconds ago it was last busy (`IDLE`), joined (`ON`, or `OVER` when that was even earlier), left
 * (`LEFT`, which the router has noted) or was last seen (`LAST`). `HERE` is online now, and nothing
 * else is known. `AMONG` (a speed) and `MAYBE` (seconds ago) are about its way, which somebody uses
 * or used, perhaps this device. */
data class Glance(val hint: Hint, val value: Double)

/** All lists have the oldest first. */
data class Presence(
    val now: Long,
    val covered: List<Visit> = emptyList(), // when the log is known
    val joined: Map<String, List<Visit>> = emptyMap(), // on the router's own Wi-Fi
    val seen: Map<String, List<Sighting>> = emptyMap(),
) {
    /** Is the log known up to now? */
    val fresh = covered.isNotEmpty() && now - covered.last().to <= TOGETHER

    /** The visit to the router's Wi-Fi that is not over. */
    fun visit(key: String) = joined[key]?.lastOrNull()?.takeIf { fresh && it.to >= covered.last().to }

    /** Has it joined even before that visit begins? */
    fun earlier(visit: Visit) = visit.from <= covered.first().from

    /** When it left the router's Wi-Fi for the last time. */
    fun left(key: String) = joined[key]?.lastOrNull()?.to?.takeIf { fresh && visit(key) == null }

    /** When it was last seen online. */
    fun met(key: String) = seen[key]?.lastOrNull { it.sight != Sight.AWAY }?.to

    /** The whole time from the first line to the last, without a gap. */
    fun stays(key: String): List<Stay> {
        val found = mutableListOf<Stay>()
        for (part in covered) {
            found.lastOrNull()?.let { found += Stay(it.to, part.from, null) }
            var begin = part.from
            for (visit in joined[key].orEmpty()) {
                val on = maxOf(visit.from, begin)
                val off = minOf(visit.to, part.to)
                if (on >= off) continue
                if (on > begin) found += Stay(begin, on, false)
                found += Stay(on, off, true)
                begin = off
            }
            if (begin < part.to) found += Stay(begin, part.to, false)
        }
        return found
    }

    fun toText(router: String) = toJson(
        mapOf(
            "router" to router,
            "covered" to covered.map { listOf(it.from, it.to) },
            "joined" to joined.mapValues { (_, all) -> all.map { listOf(it.from, it.to) } },
            "seen" to seen.mapValues { (_, all) -> all.map { listOf(it.from, it.to, it.sight.ordinal) } },
        ),
    )

    companion object {
        /** Damage and another router only mean a new beginning. */
        fun of(text: String?, router: String): Presence = try {
            val saved = JSONObject(text.orEmpty())
            fun JSONArray.lists() = (0 until length()).map(::getJSONArray)
            fun JSONObject.lists() = keys().asSequence().associateWith { getJSONArray(it).lists() }
            fun visit(one: JSONArray) = Visit(one.getLong(0), one.getLong(1))
            Presence(
                0, saved.getJSONArray("covered").lists().map(::visit),
                saved.getJSONObject("joined").lists().mapValues { (_, all) -> all.map(::visit) },
                saved.getJSONObject("seen").lists().mapValues { (_, all) -> all.map { Sighting(it.getLong(0), it.getLong(1), Sight.entries[it.getInt(2)]) } },
            ).takeIf { saved.getString("router") == router }
        } catch (e: JSONException) {
            null
        } catch (e: IndexOutOfBoundsException) {
            null
        } ?: Presence(0)
    }
}

/** `lines` have the oldest first. `now` is the router's time, which is `here` for this phone. The
 * router begins in an old year after a restart, until it knows the time; those lines are moved to
 * where they belong. */
fun readLog(lines: List<LogLine>, now: LocalDateTime, here: Long): Log {
    class Event(val at: Long, val line: LogLine)

    val parts = mutableListOf(mutableListOf<Event>()) // between restarts, and in each the newest first
    var shift: Duration? = null
    var newer = now
    var raw = now
    for (line in lines.asReversed()) {
        val early = Duration.between(line.at, now) > UNSET
        if (early && (shift == null || line.at > raw)) {
            if (shift != null) parts += mutableListOf<Event>() // started twice before it knew the time
            shift = Duration.between(line.at, newer)
        } else if (!early && shift != null) {
            parts += mutableListOf<Event>()
            shift = null
        }
        raw = line.at
        newer = minOf(line.at + (shift ?: Duration.ZERO), newer)
        parts.last() += Event(here - Duration.between(newer, now).seconds, line)
    }
    val covered = mutableListOf<Visit>()
    val there = mutableMapOf<String, MutableList<Visit>>()
    for ((n, part) in parts.asReversed().withIndex()) {
        if (part.isEmpty()) continue
        val begin = part.last().at
        val end = if (n == parts.lastIndex) here else part.first().at
        covered += Visit(begin, end)
        val open = mutableMapOf<String, Long>()
        val met = mutableSetOf<String>()
        for (event in part.asReversed()) {
            val key = event.line.key ?: continue
            if (event.line.joined) {
                open.putIfAbsent(key, event.at)
            } else if (key in open || n == 0 && key !in met) { // it was there before the log begins
                there.getOrPut(key) { mutableListOf() } += Visit(open.remove(key) ?: begin, event.at)
            }
            met += key
        }
        for ((key, since) in open) there.getOrPut(key) { mutableListOf() } += Visit(since, end)
    }
    return Log(covered, there)
}

/** Without breaks of up to `gap` seconds. */
private fun merged(visits: List<Visit>, gap: Long): List<Visit> {
    val done = mutableListOf<Visit>()
    for (one in visits.sortedWith(compareBy({ it.from }, { it.to }))) {
        val last = done.lastOrNull()
        if (last != null && one.from - last.to <= gap) done[done.lastIndex] = Visit(last.from, maxOf(last.to, one.to)) else done += one
    }
    return done
}

private fun List<Visit>.within(from: Long, to: Long) = map { Visit(maxOf(it.from, from), minOf(it.to, to)) }.filter { it.to > it.from }

/** One more look at a device. */
private fun List<Sighting>.and(now: Long, sight: Sight): List<Sighting> {
    val last = lastOrNull()
    val same = last != null && now - last.to <= TOGETHER && (sight == Sight.AWAY) == (last.sight == Sight.AWAY)
    return if (same) dropLast(1) + Sighting(last!!.from, now, maxOf(last.sight, sight)) else this + Sighting(now, now, sight)
}

/** Adds what is seen now. `onAir` are those on the Wi-Fi now, who may have been there all the time
 * that the log covers. */
fun Presence.plus(now: Long, sights: Map<String, Sight>, log: Log? = null, onAir: Collection<String> = emptyList()): Presence {
    val first = now - DAYS_KEPT
    var known = covered.within(first, now)
    val visits = joined.mapValues { (_, all) -> all.within(first, now) }.toMutableMap()
    if (log != null) {
        val since = known.lastOrNull()?.to ?: first // what is known already stays as it is
        val always = if (log.covered.size == 1) onAir.filter { it !in log.there }.associateWith { log.covered } else emptyMap()
        for ((key, all) in log.there + always) visits[key] = merged(visits[key].orEmpty() + all.within(since, now), BLIP)
        known = merged(known + log.covered.within(since, now), 0)
    }
    val looks = seen.mapValues { (_, all) -> all.filter { it.to > first && it.to <= now } }.toMutableMap()
    for ((key, sight) in sights) {
        if (sight != Sight.AWAY || key in looks) looks[key] = looks[key].orEmpty().and(now, sight)
    }
    return Presence(
        now, known, visits.filterValues { it.isNotEmpty() }.mapValues { it.value.takeLast(MOST) },
        looks.filterValues { it.isNotEmpty() }.mapValues { it.value.takeLast(MOST) },
    )
}

/** The few things to know about a device at first sight, the most important one first. `speed` is
 * what it uses now, or null, and `shared` what its way carries while nobody can tell for whom. */
fun firstSight(key: String, active: Boolean, speed: Double?, shared: Double?, usage: Usage?, presence: Presence?): List<Glance> {
    val now = presence?.now ?: return emptyList()
    fun ago(hint: Hint, at: Long) = Glance(hint, (now - at).toDouble())
    val seen = usage?.seen?.get(key)
    if (active) {
        val visit = presence.visit(key)
        val worked = if (speed != null) Glance(Hint.BUSY, speed) else seen?.busy?.let { ago(Hint.IDLE, it) }
        val perhaps = when {
            speed != null -> null
            shared != null -> Glance(Hint.AMONG, shared)
            else -> seen?.shared?.takeIf { it > (seen?.busy ?: 0) }?.let { ago(Hint.MAYBE, it) }
        }
        val since = visit?.let { ago(if (presence.earlier(it)) Hint.OVER else Hint.ON, it.from) }
        return listOfNotNull(perhaps, worked, since).ifEmpty { listOf(Glance(Hint.HERE, 0.0)) }
    }
    val left = presence.left(key)
    val met = maxOf(seen?.online ?: 0, presence.met(key) ?: 0)
    return when {
        left != null && met - left <= BLIP -> listOf(ago(Hint.LEFT, left)) // the list is up to a minute behind the log
        met > 0 -> listOf(ago(Hint.LAST, met))
        else -> emptyList()
    }
}

/** One day of a report. `stays` has the newest first, and is empty without a log about the device. */
data class Day(val date: LocalDate, val stays: List<Stay>, val looks: List<Sighting>) {
    /** Seconds on the router's Wi-Fi. */
    val joined = stays.filter { it.joined == true }.sumOf { it.to - it.from }
}

/** The report about one device: each day from today back, while something is known. */
fun Presence.days(key: String, most: Int = 7, zone: ZoneId = ZoneId.systemDefault()): List<Day> {
    val end = if (fresh) covered.last().to else now
    val today = Instant.ofEpochSecond(end).atZone(zone).toLocalDate()
    val all = if (key in joined) stays(key) else emptyList()
    return (0 until most).map { back ->
        val date = today.minusDays(back.toLong())
        val from = date.atStartOfDay(zone).toEpochSecond()
        val to = minOf(date.plusDays(1).atStartOfDay(zone).toEpochSecond(), end)
        val stays = all.map { it.copy(from = maxOf(it.from, from), to = minOf(it.to, to)) }.filter { it.to > it.from }.toMutableList()
        if (stays.isNotEmpty() && stays.first().from > from) stays.add(0, Stay(from, stays.first().from, null))
        if (stays.isNotEmpty() && stays.last().to < to) stays += Stay(stays.last().to, to, null) // the log could not be read since
        val known = stays.takeIf { some -> some.any { it.joined != null } }.orEmpty()
        val looks = seen[key].orEmpty().filter { Instant.ofEpochSecond(it.from).atZone(zone).toLocalDate() == date }
        Day(date, known.asReversed().toList(), looks)
    }.filter { it.stays.isNotEmpty() || it.looks.isNotEmpty() }
}
