package weip.app

import android.content.Context
import java.time.Instant
import java.time.LocalDateTime
import java.time.LocalTime
import java.time.ZoneId
import java.util.Locale
import weip.AIR
import weip.Glance
import weip.Hint
import weip.Home
import weip.LAST_HOURS
import weip.LAST_MINUTES
import weip.Row
import weip.Sight
import weip.TimeUnit
import weip.busyFrom
import weip.days
import weip.hoursText
import weip.lastingText
import weip.ltr
import weip.signalText
import weip.sizeText
import weip.speedText
import weip.way

/** What the counters of the router say, in words. */

private fun at(moment: Long) = LocalDateTime.ofInstant(Instant.ofEpochSecond(moment), ZoneId.systemDefault())

private fun Context.wayName(way: String) = if (way == AIR) getString(R.string.via_wifi) else getString(R.string.via_cable, isolated(way))

/** Each way that somebody is on now, with their names. The Wi-Fi comes first. */
private fun ways(home: Home) = home.rows.filter { it.device.active && it.device.way.isNotEmpty() }
    .groupBy({ it.device.way }, { it.name }).toSortedMap(compareBy<String>({ it != AIR }, { it }))

/** The way of a device that somebody uses now while nobody can tell who, in words, or null. */
fun Context.sharedWay(home: Home, row: Row) =
    if (home.traffic(row).let { it == null || it.busy != null }) null else if (row.device.wifi) getString(R.string.way_wifi) else isolated(row.device.way)

/** How long, the way people say it, and never longer than it was. */
fun Context.spanText(seconds: Long): String {
    fun count(words: Int, number: Long) = resources.getQuantityString(words, number.toInt(), "$number")
    val minutes = maxOf(seconds, 0) / 60
    val hours = minutes / 60
    val days = hours / 24
    return when {
        minutes == 0L -> getString(R.string.span_seconds)
        minutes == 15L -> getString(R.string.span_quarter)
        minutes == 30L -> getString(R.string.span_half_hour)
        hours == 0L -> count(R.plurals.span_minutes, minutes)
        days == 0L && minutes % 60 >= 30 -> getString(R.string.span_half, count(R.plurals.span_hours, hours))
        days == 0L -> count(R.plurals.span_hours, hours)
        days < 30 -> count(R.plurals.span_days, days)
        else -> count(R.plurals.span_months, days / 30)
    }
}

/** One sentence about now, or null before the second count. */
fun Context.trafficNow(home: Home): String? {
    val usage = home.usage ?: return null
    val said = ways(home).keys.mapNotNull { way ->
        val there = home.rows.count { it.device.active && it.device.way == way }
        usage.lately(way, busyFrom(there))?.let { flow ->
            getString(R.string.usage_way, wayName(way), if (flow.speed >= busyFrom(there)) speedText(flow.speed) else getString(R.string.usage_quiet))
        }
    }
    return if (said.isEmpty()) null else getString(R.string.usage_now, said.joinToString(getString(R.string.comma)))
}

/** The few things to know about a device at first sight, each with the colour of its age. */
fun Context.hints(glances: List<Glance>): List<Pill> = glances.map { (hint, value) ->
    val seconds = value.toLong()
    val (look, sign) = when (if (hint == Hint.BUSY || hint == Hint.AMONG) TimeUnit.SECONDS else TimeUnit.of(seconds)) {
        TimeUnit.SECONDS -> Look.SECONDS to R.drawable.sign_seconds
        TimeUnit.MINUTES -> Look.MINUTES to R.drawable.sign_minutes
        TimeUnit.HOURS -> Look.HOURS_AGO to R.drawable.sign_hours
        TimeUnit.DAYS -> Look.DAYS to R.drawable.sign_days
        TimeUnit.MONTHS -> Look.MONTHS to R.drawable.sign_months
    }
    val words = when (hint) {
        Hint.BUSY -> R.string.glance_busy
        Hint.AMONG -> R.string.glance_among
        Hint.MAYBE -> R.string.glance_maybe
        Hint.IDLE -> R.string.glance_idle
        Hint.ON -> R.string.glance_on
        Hint.OVER -> R.string.glance_over
        Hint.HERE -> R.string.glance_here
        Hint.LEFT -> R.string.glance_left
        Hint.LAST -> R.string.glance_last
    }
    Pill(getString(words, if (hint == Hint.BUSY || hint == Hint.AMONG) speedText(value) else spanText(seconds)), look, sign)
}

private fun Context.since(words: Int, home: Home, moment: Long): String {
    val now = home.presence?.now ?: home.usage?.last?.at ?: moment
    return getString(words, moment(moment), lastingText(now - moment))
}

/** What is known about one device. */
fun Context.activity(home: Home, row: Row): List<String> {
    val usage = home.usage
    val presence = home.presence
    val traffic = home.traffic(row)
    val seen = usage?.seen?.get(row.device.key)
    val period = lastingText(traffic?.seconds ?: 0)
    val hub = home.rows.any { it.hub && it.device.active && it.device.way == row.device.way }
    val signal = row.device.signal?.takeIf { row.device.active }
    return listOfNotNull(
        getString(R.string.hub_note).takeIf { row.hub },
        when (traffic?.busy) {
            true -> getString(R.string.use_busy, speedText(traffic.speed), period)
            false -> getString(R.string.use_quiet, period)
            null -> traffic?.let { getString(R.string.use_among, speedText(it.speed), "${it.among}") }
        },
        getString(R.string.hub_hint).takeIf { traffic != null && traffic.busy == null && !hub },
        seen?.busy?.takeIf { traffic?.busy != true }?.let { since(R.string.last_busy, home, it) },
        seen?.shared?.takeIf { it > (seen.busy ?: 0) && (traffic == null || traffic.busy != null) }?.let { since(R.string.last_shared, home, it) },
        presence?.takeIf { row.device.active }?.run {
            visit(row.device.key)?.let { since(if (earlier(it)) R.string.joined_before else R.string.joined_at, home, it.from) }
        },
        presence?.takeIf { !row.device.active }?.let { home.glance(row).firstOrNull() }?.let {
            since(if (it.hint == Hint.LEFT) R.string.left_at else R.string.last_online, home, presence.now - it.value.toLong())
        },
        signal?.let { dbm ->
            // The limits are those of the router's own page.
            val level = when {
                dbm > -50 -> R.string.signal_3
                dbm > -61 -> R.string.signal_2
                dbm > -70 -> R.string.signal_1
                else -> R.string.signal_0
            }
            getString(R.string.device_signal, getString(level), signalText(dbm))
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
            getString(if (it.exact) R.string.usage_since else R.string.usage_least, lastingText(it.seconds), sizeText(it.down), sizeText(it.up))
        }
        lines += (listOfNotNull(now) + before).joinToString("\n").ifEmpty { getString(R.string.usage_wait) } to R.color.text
    }
    return lines + (getString(R.string.usage_note) to R.color.dim)
}

/** The end of a day is 24:00 and not the beginning of the next one. */
private fun clock(moment: Long, end: Boolean = false) = at(moment).run {
    if (end && toLocalTime() == LocalTime.MIDNIGHT) "24:00" else String.format(Locale.ROOT, "%02d:%02d", hour, minute)
}

/** The whole report about one device, with the colours. What nobody saw is said too. */
fun Context.timeline(home: Home, row: Row): List<Pair<String, Int>> {
    val device = row.device
    val lines = mutableListOf(isolated(row.name) to R.color.title)
    lines += listOf(device.ip, device.key).filter { it.isNotEmpty() }.joinToString("\n") { isolated(it) } to R.color.dim
    lines += activity(home, row).map { it to R.color.text }
    home.usage?.takeIf { device.active && device.way.isNotEmpty() }?.run { flow(device.way, since(LAST_HOURS)) }?.let {
        val words = if (it.exact) R.string.timeline_usage else R.string.timeline_usage_least
        lines += getString(words, wayName(device.way), lastingText(it.seconds), sizeText(it.down), sizeText(it.up)) to R.color.text
        val others = home.rows.count { one -> one.device.active && one.device.way == device.way } - 1
        lines += if (others > 0) {
            getString(R.string.timeline_shared, isolated("$others")) to R.color.warn
        } else {
            getString(R.string.timeline_alone) to R.color.good
        }
    }
    val days = home.presence?.days(device.key).orEmpty()
    val logged = days.filter { it.stays.isNotEmpty() }
    if (logged.isNotEmpty()) {
        lines += getString(R.string.timeline_total, lastingText(logged.sumOf { it.joined }), isolated("${logged.size}")) to R.color.text
    }
    val today = home.presence?.let { at(it.now).toLocalDate() }
    for (day in days) {
        val name = when (day.date) {
            today -> getString(R.string.day_today)
            today?.minusDays(1) -> getString(R.string.day_yesterday)
            else -> ltr(String.format(Locale.ROOT, "%02d/%02d", day.date.dayOfMonth, day.date.monthValue))
        }
        lines += (if (day.stays.isEmpty()) name else getString(R.string.timeline_day, name, lastingText(day.joined))) to R.color.title
        for (stay in day.stays) {
            val (words, colour) = when (stay.joined) {
                true -> R.string.timeline_on to R.color.good
                false -> R.string.timeline_off to R.color.text
                null -> R.string.timeline_unknown to R.color.dim
            }
            lines += getString(words, hoursText(clock(stay.from), clock(stay.to, end = true)), lastingText(stay.to - stay.from)) to colour
        }
        if (day.looks.isNotEmpty()) {
            val looks = day.looks.joinToString(getString(R.string.comma)) {
                val words = when (it.sight) {
                    Sight.AWAY -> R.string.look_away
                    Sight.ONLINE -> R.string.look_online
                    Sight.BUSY -> R.string.look_busy
                }
                getString(words) + " " + if (it.to - it.from < 60) ltr(clock(it.from)) else hoursText(clock(it.from), clock(it.to))
            }
            lines += getString(R.string.timeline_looks, looks) to R.color.dim
        }
    }
    if (days.isEmpty()) lines += getString(R.string.timeline_nothing) to R.color.warn
    return lines + (getString(if (logged.isEmpty()) R.string.timeline_note_cable else R.string.timeline_note) to R.color.dim)
}
