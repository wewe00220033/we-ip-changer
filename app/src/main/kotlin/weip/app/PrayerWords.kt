package weip.app

import android.content.Context
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale
import weip.BY_HAND
import weip.City
import weip.FRIDAY
import weip.MOST_PRAYER_NAME
import weip.Message
import weip.Method
import weip.Place
import weip.PrayerBook
import weip.PrayerCut
import weip.PrayerNews
import weip.PrayerPlan
import weip.Sky
import weip.Slot
import weip.Summer
import weip.Who
import weip.clockText
import weip.id
import weip.lastingText

/** Sentences about cuts around the prayers. The program on the computer has the same in wording.py. */

private val SKY = mapOf(
    Sky.FAJR to R.string.prayer_fajr, Sky.SUNRISE to R.string.prayer_sunrise, Sky.DHUHR to R.string.prayer_dhuhr,
    Sky.ASR to R.string.prayer_asr, Sky.MAGHRIB to R.string.prayer_maghrib, Sky.ISHA to R.string.prayer_isha,
)

private val CITIES = mapOf(
    City.CAIRO to R.string.city_cairo, City.GIZA to R.string.city_giza, City.ALEXANDRIA to R.string.city_alexandria,
    City.QALYUBIA to R.string.city_qalyubia, City.DAKAHLIA to R.string.city_dakahlia, City.SHARQIA to R.string.city_sharqia,
    City.GHARBIA to R.string.city_gharbia, City.MONUFIA to R.string.city_monufia, City.BEHEIRA to R.string.city_beheira,
    City.KAFR_EL_SHEIKH to R.string.city_kafr_el_sheikh, City.DAMIETTA to R.string.city_damietta, City.PORT_SAID to R.string.city_port_said,
    City.ISMAILIA to R.string.city_ismailia, City.SUEZ to R.string.city_suez, City.NORTH_SINAI to R.string.city_north_sinai,
    City.SOUTH_SINAI to R.string.city_south_sinai, City.RED_SEA to R.string.city_red_sea, City.MATRUH to R.string.city_matruh,
    City.FAIYUM to R.string.city_faiyum, City.BENI_SUEF to R.string.city_beni_suef, City.MINYA to R.string.city_minya,
    City.ASYUT to R.string.city_asyut, City.NEW_VALLEY to R.string.city_new_valley, City.SOHAG to R.string.city_sohag,
    City.QENA to R.string.city_qena, City.LUXOR to R.string.city_luxor, City.ASWAN to R.string.city_aswan,
)

fun Context.nameOf(sky: Sky): String = getString(SKY.getValue(sky))

fun Context.nameOf(city: City?): String = getString(CITIES[city] ?: R.string.city_own)

fun Context.nameOf(method: Method): String = getString(
    when (method) {
        Method.EGYPT -> R.string.method_egypt
        Method.MWL -> R.string.method_mwl
        Method.MAKKAH -> R.string.method_makkah
        Method.KARACHI -> R.string.method_karachi
        Method.ISNA -> R.string.method_isna
    },
)

fun Context.nameOf(summer: Summer): String = getString(
    when (summer) {
        Summer.AUTO -> R.string.prayer_summer_auto
        Summer.ON -> R.string.prayer_summer_on
        Summer.OFF -> R.string.prayer_summer_off
    },
)

fun Context.noticeText(minutes: Int): String = getString(
    when (minutes) {
        0 -> R.string.prayer_notice_0
        5 -> R.string.prayer_notice_5
        10 -> R.string.prayer_notice_10
        else -> R.string.prayer_notice_2
    },
)

fun Context.nameOf(slot: Slot): String = when {
    slot.id == BY_HAND -> getString(R.string.prayer_now)
    slot.name.isNotEmpty() -> isolated(slot.name)
    slot.id == FRIDAY -> getString(R.string.prayer_friday)
    else -> Sky.entries.firstOrNull { it.id == slot.id }?.let { nameOf(it) } ?: getString(R.string.prayer_other)
}

fun Context.listed(names: List<String>) = names.distinct().joinToString(getString(R.string.comma))

fun Context.nameOf(cut: PrayerCut) = listed(cut.parts.map { nameOf(it.slot) })

/** An hour and a half has words too. */
private fun Context.lengthText(minutes: Int) =
    if (minutes < 60 || minutes % 30 == 0 && minutes < 24 * 60) spanText(minutes * 60L) else lastingText(minutes * 60L)

/** So many minutes before what the slot is tied to. Less than 0 is after it. */
fun Context.beside(slot: Slot, minutes: Int): String {
    if (slot.anchor == null) return getString(R.string.prayer_at_clock, isolated(clockText((slot.clock - minutes).mod(24 * 60))))
    val sun = slot.anchor == Sky.SUNRISE
    val length = lengthText(kotlin.math.abs(minutes))
    return when {
        minutes > 0 -> getString(if (sun) R.string.prayer_before_sun else R.string.prayer_before, length)
        minutes < 0 -> getString(if (sun) R.string.prayer_later_sun else R.string.prayer_later, length)
        else -> getString(if (sun) R.string.prayer_at_sun else R.string.prayer_at)
    }
}

/** On the button of a prayer in the editor. */
fun Context.shortly(slot: Slot): String {
    val end = if (slot.after) getString(R.string.prayer_slot_after, beside(slot, -slot.minutes)) else getString(R.string.prayer_slot_length, lengthText(slot.minutes))
    return getString(R.string.prayer_slot, beside(slot, slot.before), end)
}

/** 19/03/2026 for 2026-03-19. */
fun dateText(day: String): String = isolated(LocalDate.parse(day).format(DateTimeFormatter.ofPattern("dd/MM/yyyy", Locale.ROOT)))

/** What a plan does, with one sentence for all prayers that are alike. */
fun Context.rules(plan: PrayerPlan): String {
    val every = List(7) { true }
    val alike = plan.slots.filter { it.on }.groupBy {
        listOf(it.anchor == Sky.SUNRISE, it.clock.takeIf { _ -> it.anchor == null }, it.before, it.after, it.minutes, if (it.id == FRIDAY) every else it.days, it.last)
    }
    return alike.values.joinToString(" ") { slots ->
        val slot = slots.first()
        val names = listed(slots.map { nameOf(it) })
        val begin = beside(slot, slot.before)
        val said = if (slot.after) {
            getString(R.string.prayer_rule_after, names, begin, beside(slot, -slot.minutes))
        } else {
            getString(R.string.prayer_rule_length, names, begin, lengthText(slot.minutes))
        }
        val days = resources.getStringArray(R.array.days)
        val some = if (slot.id == FRIDAY || slot.days == every) null else getString(R.string.prayer_on_days, listed(weekOrder().filter { slot.days[it] }.map { days[it] }))
        val last = slot.last.ifEmpty { null }?.let { getString(R.string.prayer_until_day, dateText(it)) }
        listOfNotNull(said, some, last).joinToString(" ")
    }
}

/** `names` has what the user calls each address. */
fun Context.whom(plan: PrayerPlan, names: Map<String, String>): String = when {
    plan.who == Who.OTHERS -> getString(R.string.prayer_who_others)
    plan.who == Who.ALL -> getString(R.string.prayer_who_all)
    // As they were when the plan was made: an alarm rings while nobody has asked the router for names.
    plan.name.isNotEmpty() && (plan.people + plan.keys).any { it !in names } -> isolated(plan.name)
    else -> listed(plan.people.map { getString(R.string.prayer_person, isolated(names[it] ?: it)) } + plan.keys.map { isolated(names[it] ?: it) })
}

/** The plan with the names that its devices have now. */
fun Context.withName(plan: PrayerPlan, names: Map<String, String>, old: PrayerPlan?): PrayerPlan = plan.copy(
    name = when {
        plan.who != Who.THESE -> ""
        (plan.people + plan.keys).all { it in names } -> whom(plan, names).replace(Regex("[\u2066-\u2069]"), "").take(MOST_PRAYER_NAME)
        old != null && old.people == plan.people && old.keys == plan.keys -> old.name
        else -> ""
    },
)

/** On the clocks of that place. */
fun Context.moment(place: Place, at: Long, now: Long) = moment(place.wall(at), place.wall(now).toLocalDate())

fun timeText(place: Place, at: Long) = isolated(place.wall(at).run { clockText(hour * 60 + minute) })

/** How it is with a plan now, each sentence with its colour. */
fun Context.states(book: PrayerBook, plan: PrayerPlan, now: Long): List<Pair<String, Int>> {
    val said = mutableListOf<Pair<String, Int>>()
    book.running(plan, now)?.let { said += getString(R.string.prayer_running, moment(book.place, it.end, now), nameOf(it)) to R.color.bad }
    if (book.paused > now) return said // said once, for all of them
    if (!plan.enabled) {
        said += getString(R.string.prayer_off) to R.color.warn
        return said
    }
    if (plan.paused > now) said += getString(R.string.prayer_paused, moment(book.place, plan.paused, now)) to R.color.warn
    val out = book.parts(plan, now).filter { it.skipped && it.start > now }
    if (out.isNotEmpty()) {
        said += getString(R.string.prayer_skipped, listed(out.map { "${nameOf(it.slot)} (${moment(book.place, it.start, now)})" })) to R.color.warn
    }
    val next = book.coming(plan, now)
    said += if (next == null) {
        getString(R.string.prayer_no_next) to R.color.text
    } else {
        getString(R.string.prayer_next, nameOf(next), moment(book.place, next.start, now), timeText(book.place, next.end)) to R.color.text
    }
    return said
}

/** How a cut went. */
fun Context.words(news: PrayerNews, place: Place, now: Long): String {
    val problem = news.problem
    return when {
        problem != null -> words(Message(news.text, words(problem)))
        news.names.isEmpty() -> words(Message(news.text))
        else -> words(Message(news.text, moment(place, news.until, now), news.names.joinToString(getString(R.string.comma))))
    }
}
