package weip.app

import android.content.Context
import java.time.Instant
import java.time.LocalDateTime
import java.time.ZoneId
import java.util.Locale
import kotlin.math.roundToInt
import kotlin.math.roundToLong
import weip.AIR
import weip.BUSY
import weip.Home
import weip.LAST_HOURS
import weip.LAST_MINUTES
import weip.Row
import weip.way

/** What the counters of the router say, in words. */

private fun one(value: Double) = String.format(Locale.ROOT, "%.1f", value)

/** From bytes in a second to what providers count in. */
fun Context.speedText(speed: Double): String {
    val kilobits = speed * 8 / 1000
    return if (kilobits >= 1000) getString(R.string.speed_m, isolated(one(kilobits / 1000))) else getString(R.string.speed_k, isolated("${kilobits.roundToInt()}"))
}

fun Context.sizeText(bytes: Long): String {
    val millions = bytes / 1e6
    return when {
        millions < 1 -> getString(R.string.size_small)
        millions < 1000 -> getString(R.string.size_m, isolated("${millions.roundToInt()}"))
        else -> getString(R.string.size_g, isolated(one(millions / 1000)))
    }
}

private fun Context.age(seconds: Long): String {
    val minutes = (seconds / 60.0).roundToLong()
    return if (minutes < 60) getString(R.string.age_minutes, "${maxOf(minutes, 1L)}") else getString(R.string.age_hours, "${minutes / 60}", "${minutes % 60}")
}

private fun Context.ago(at: Long) = moment(LocalDateTime.ofInstant(Instant.ofEpochSecond(at), ZoneId.systemDefault()))

private fun Context.wayName(way: String) = if (way == AIR) getString(R.string.via_wifi) else getString(R.string.via_cable, isolated(way))

/** Each way that somebody is on now, with their names. The Wi-Fi comes first. */
private fun ways(home: Home) = home.rows.filter { it.device.active && it.device.way.isNotEmpty() }
    .groupBy({ it.device.way }, { it.name }).toSortedMap(compareBy<String>({ it != AIR }, { it }))

/** One sentence about now, or null before the second count. */
fun Context.trafficNow(home: Home): String? {
    val usage = home.usage ?: return null
    val said = ways(home).keys.mapNotNull { way ->
        usage.flow(way, usage.now)?.let { flow ->
            getString(R.string.usage_way, wayName(way), if (flow.speed >= BUSY) speedText(flow.speed) else getString(R.string.usage_quiet))
        }
    }
    return if (said.isEmpty()) null else getString(R.string.usage_now, said.joinToString(getString(R.string.comma)))
}

/** What is known about one device. */
fun Context.activity(home: Home, row: Row): List<String> {
    val usage = home.usage
    val traffic = home.traffic(row)
    val seen = usage?.seen?.get(row.device.key)
    val seconds = usage?.now?.let { "${usage.last.at - it.at}" }.orEmpty()
    val signal = row.device.signal?.takeIf { row.device.active }
    return listOfNotNull(
        when (traffic?.busy) {
            true -> getString(R.string.use_busy, speedText(traffic.speed), seconds)
            false -> getString(R.string.use_quiet, seconds)
            null -> traffic?.let { getString(R.string.use_among, speedText(it.speed), "${it.among}") }
        },
        seen?.busy?.takeIf { traffic?.busy != true }?.let { getString(R.string.last_busy, ago(it)) },
        seen?.takeIf { !row.device.active }?.let { getString(R.string.last_online, ago(it.online)) },
        signal?.let { dbm ->
            // The limits are those of the router's own page.
            val level = when {
                dbm > -50 -> R.string.signal_3
                dbm > -61 -> R.string.signal_2
                dbm > -70 -> R.string.signal_1
                else -> R.string.signal_0
            }
            getString(R.string.device_signal, getString(level), isolated("$dbm"))
        },
    )
}

/** Paragraphs and their colours: what each way has carried now, in the last minutes and in the last hours. */
fun Context.usageFacts(home: Home): List<Pair<String, Int>> {
    val usage = home.usage ?: return listOf(getString(R.string.usage_none) to R.color.warn)
    val lines = mutableListOf<Pair<String, Int>>()
    for ((way, names) in ways(home)) {
        lines += getString(R.string.usage_who, wayName(way), names.joinToString(getString(R.string.comma)) { isolated(it) }) to R.color.title
        val now = usage.flow(way, usage.now)?.let {
            getString(R.string.usage_speed, speedText(it.down.toDouble() / it.seconds), speedText(it.up.toDouble() / it.seconds))
        }
        val before = listOf(LAST_MINUTES, LAST_HOURS).mapNotNull { usage.flow(way, usage.since(it)) }.map {
            getString(if (it.exact) R.string.usage_since else R.string.usage_least, age(it.seconds), sizeText(it.down), sizeText(it.up))
        }
        lines += (listOfNotNull(now) + before).joinToString("\n").ifEmpty { getString(R.string.usage_wait) } to R.color.text
    }
    return lines + (getString(R.string.usage_note) to R.color.dim)
}
