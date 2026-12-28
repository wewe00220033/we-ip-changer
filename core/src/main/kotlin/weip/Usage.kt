package weip

import kotlin.math.abs
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/** Who uses the network now, as far as the router can tell.
 *
 * It counts bytes for each way into the home, which is a cable port or the Wi-Fi as a whole, and
 * never for a single device. So a device is only called busy or quiet where that follows: on a
 * quiet way everybody is quiet, and on a busy one it must be the only device that is left. What
 * this phone moved itself is known here, and is taken off first. A device that is cut cannot be the
 * one, and neither is an access point that only passes on what others use. The Windows program works
 * the same. */

const val AIR = "WIFI"
private const val IDLE = 3000.0 // bytes in a second. Four idle devices together were measured at 170 to 1400, and once at 3000
private const val IDLE_EACH = 500.0
const val NEXT_COUNT = 10 // seconds until the second count
val LAST_MINUTES = Span(300, 120, 1800)
val LAST_HOURS = Span(18_000, 3600, 86_400)

private val NOW = 5L..120L // seconds between two counts that say something about now
private const val RECENT = 75L // a video comes in portions, so what is quiet for some seconds may be busy in a minute
private const val HEADER = 40.0 // the router counts at least so many bytes more for each packet
private const val HEADER_SLACK = 40.0 // and up to so many on top of that
private const val SMALL = 60.0 // bytes in a small packet
private const val SLACK = 0.05 // and it does not count in the same moment
private const val KEPT = 24 * 3600L
private const val FINE = 600L // seconds with every count
private const val COARSE = 240L // later only one in so many
private const val TURN = 1L shl 32 // these counters begin again at zero after this many
private const val LARGEST = 1600L // bytes in one packet
private const val REMEMBERED = 90 * 24 * 3600L

/** From this speed on, somebody among so many devices uses the network. Every device that is only
 * connected says something now and then. */
fun busyFrom(count: Int) = IDLE + IDLE_EACH * count

/** Seconds: wanted, and the least and most that will do. */
class Span(val wanted: Long, val least: Long, val most: Long)

/** Bytes to and from the devices, and the packets of both. */
data class Moved(val down: Long, val up: Long, val packetsDown: Long = 0, val packetsUp: Long = 0) {
    operator fun plus(other: Moved) = Moved(down + other.down, up + other.up, packetsDown + other.packetsDown, packetsUp + other.packetsUp)
}

/** "LAN4", or `AIR` for every network of the router's own, or "" when it is not known. */
val Device.way get() = if (wifi) AIR else if (wired) port.uppercase(java.util.Locale.ROOT) else ""

/** `own` is what this phone has moved over the Wi-Fi, when Android tells. */
data class Count(val at: Long, val ways: Map<String, Moved>, val own: Moved? = null)

/** Without `exact` it was at least this much. */
data class Flow(val down: Long, val up: Long, val seconds: Long, val exact: Boolean, val packets: Long = 0) {
    val speed get() = (down + up).toDouble() / seconds
}

/** `busy` is null when somebody on its way is, and nobody can tell who. Then `speed` is of all `among`.
 * It was measured for so many `seconds`. */
data class Traffic(val busy: Boolean?, val speed: Double, val among: Int = 1, val seconds: Long = 0)

/** When a device was last online, last busy, and last on a way that somebody unknown used, in seconds
 * since 1970. */
data class Seen(val online: Long, val busy: Long? = null, val shared: Long? = null)

data class Usage(val counts: List<Count>, val devices: Map<String, Traffic> = emptyMap(), val seen: Map<String, Seen> = emptyMap()) {
    val last = counts.last()

    /** The count to compare the newest one with, for what goes on now. */
    val now = counts.dropLast(1).lastOrNull { last.at - it.at in NOW }

    /** The counts to compare the newest one with, the latest first. */
    val recent = counts.dropLast(1).asReversed().filter { last.at - it.at in NOW.first..RECENT }.ifEmpty { listOfNotNull(now) }

    /** What goes on now: the shortest time in which it was at least this fast, or simply the shortest. */
    fun lately(way: String, least: Double): Flow? {
        val found = recent.mapNotNull { flow(it, last, way) }
        return found.firstOrNull { it.speed >= least } ?: found.firstOrNull()
    }

    /** The older count that comes closest to this. */
    fun since(span: Span) = counts.filter { last.at - it.at in span.least..span.most }.minByOrNull { abs(last.at - it.at - span.wanted) }

    fun flow(way: String, since: Count?) = since?.let { flow(it, last, way) }

    fun toText(router: String) = toJson(
        mapOf(
            "router" to router,
            "counts" to counts.map { mapOf("at" to it.at, "ways" to it.ways.mapValues { (_, moved) -> moved.list() }, "own" to it.own?.list().orEmpty()) },
            "seen" to seen.mapValues { (_, one) -> listOf(one.online, one.busy ?: JSONObject.NULL, one.shared ?: JSONObject.NULL) },
        ),
    )

    companion object {
        /** Nothing that cannot be lost, so damage and another router only mean a new beginning. */
        fun of(text: String?, router: String): Usage? = try {
            val saved = JSONObject(text.orEmpty())
            fun moved(list: JSONArray) = Moved(list.getLong(0), list.getLong(1), list.getLong(2), list.getLong(3))
            fun JSONObject.lists() = keys().asSequence().associateWith { getJSONArray(it) }
            val counts = saved.getJSONArray("counts").objects().map { one ->
                Count(one.getLong("at"), one.getJSONObject("ways").lists().mapValues { moved(it.value) }, one.getJSONArray("own").takeIf { it.length() > 0 }?.let(::moved))
            }
            fun JSONArray.time(place: Int) = if (isNull(place)) null else getLong(place) // older versions wrote less
            val seen = saved.getJSONObject("seen").lists().mapValues { (_, one) -> Seen(one.getLong(0), one.time(1), one.time(2)) }
            Usage(counts, seen = seen).takeIf { saved.getString("router") == router }
        } catch (e: JSONException) {
            null
        } catch (e: AppError) {
            null
        } catch (e: NoSuchElementException) {
            null
        }

        private fun Moved.list() = listOf(down, up, packetsDown, packetsUp)
    }
}

/** What went through between two counts. Null for a way that one of them does not have. */
fun flow(old: Count, new: Count, way: String): Flow? {
    val before = old.ways[way] ?: return null
    val after = new.ways[way] ?: return null
    val seconds = new.at - old.at
    if (seconds <= 0) return null
    val restarted = after.packetsDown < before.packetsDown || after.packetsUp < before.packetsUp
    if (restarted) return Flow(after.down, after.up, seconds, false, after.packetsDown + after.packetsUp)
    val down = Math.floorMod(after.down - before.down, TURN)
    val up = Math.floorMod(after.up - before.up, TURN)
    val packetsDown = after.packetsDown - before.packetsDown
    val packetsUp = after.packetsUp - before.packetsUp
    // So few packets could not have carried another whole turn of the counter.
    val exact = down + TURN > packetsDown * LARGEST && up + TURN > packetsUp * LARGEST
    return Flow(down, up, seconds, exact, packetsDown + packetsUp)
}

private fun ownSpeed(old: Count, new: Count): Double? {
    val before = old.own ?: return null
    val after = new.own ?: return null
    if (after.down < before.down || after.up < before.up) return null
    return (after.down - before.down + after.up - before.up).toDouble() / (new.at - old.at)
}

/** What follows from the counts for each device that is online. Those that are `cut` use nothing.
 * `hubs` connect others, and only count where nobody else is left: then the router does not see who
 * is behind them. */
fun judge(
    old: Count, new: Count, devices: Collection<Device>, own: Set<String>, cut: Set<String> = emptySet(), hubs: Set<String> = emptySet(),
): Map<String, Traffic> {
    val found = mutableMapOf<String, Traffic>()
    for ((way, there) in devices.filter { it.active && it.way.isNotEmpty() }.groupBy { it.way }) {
        val total = flow(old, new, way) ?: continue
        val keys = there.map { it.key }
        var mine = keys.filter { it in own }
        var known = if (mine.isEmpty()) 0.0 else ownSpeed(old, new) ?: -1.0
        fun packets() = minOf(total.packets.toDouble() / total.seconds, known / SMALL) // no more than its own can be
        fun slack() = known * SLACK + packets() * HEADER_SLACK
        if (known < 0 || known > total.speed + slack() + busyFrom(1)) { // unknown, or more than came through at all
            mine = emptyList()
            known = 0.0
        }
        for (key in mine) found[key] = Traffic(known >= busyFrom(1), known, 1, total.seconds)
        val left = keys - mine.toSet()
        val able = left.filter { it !in cut }.let { some -> some.filter { it !in hubs }.ifEmpty { some } }
        // All of them say something now and then, also those that cannot be the one.
        val rest = maxOf(total.speed - known - packets() * HEADER, 0.0)
        val limit = busyFrom(left.size)
        if (rest >= limit + slack()) {
            for (key in able) found[key] = Traffic(if (able.size == 1) true else null, rest, able.size, total.seconds)
        } else if (rest < limit && slack() < limit) {
            for (key in left) found[key] = Traffic(false, rest, 1, total.seconds)
        }
    }
    return found
}

/** The same for the last minute: who was busy in any part of it up to now is. Somebody who has left
 * meanwhile may have been the one, so then only the shortest time counts. */
private fun Usage.judgeLately(devices: Collection<Device>, own: Set<String>, cut: Set<String>, hubs: Set<String>): Map<String, Traffic> {
    val found = mutableMapOf<String, Traffic>()
    val gone = devices.filter { !it.active }.mapNotNull { seen[it.key]?.online }.maxOrNull() ?: 0
    for ((number, old) in recent.withIndex()) {
        if (number > 0 && gone >= old.at) break
        for ((key, one) in judge(old, last, devices, own, cut, hubs)) {
            if (key !in found || found[key]?.busy == false && one.busy != false) found[key] = one
        }
    }
    return found
}

/** Enough for the last minutes and for the last hours, in a small file. Nothing from later than the
 * newest one, which is there after the clock was set back. */
private fun thin(counts: List<Count>): List<Count> {
    val last = counts.last().at
    val kept = mutableListOf<Count>()
    for (count in counts) {
        val age = last - count.at
        if (age in 0..FINE || age in 0..KEPT && (kept.isEmpty() || count.at - kept.last().at >= COARSE)) kept += count
    }
    return kept
}

/** Adds a count to those from before, and says what follows for these devices. */
fun Usage?.plus(
    count: Count, devices: Collection<Device>, own: Set<String>, cut: Set<String> = emptySet(), hubs: Set<String> = emptySet(),
): Usage {
    val before = this?.seen.orEmpty()
    val now = Usage(thin(this?.counts.orEmpty() + count), seen = before)
    val uses = now.judgeLately(devices, own, cut, hubs)
    val here = devices.filter { it.active }.associate {
        val (use, old) = uses[it.key] to before[it.key]
        it.key to Seen(count.at, if (use?.busy == true) count.at else old?.busy, if (use != null && use.busy == null) count.at else old?.shared)
    }
    return now.copy(devices = uses, seen = (before + here).filterValues { count.at - it.online < REMEMBERED })
}
