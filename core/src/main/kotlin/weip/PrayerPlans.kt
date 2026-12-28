package weip

import java.time.LocalDate
import java.time.format.DateTimeParseException
import java.util.UUID
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/** Cuts around the prayers: who, before or after which prayers, and for how long.
 *
 * `Prayers.kt` knows when the prayers are, so this works without the internet. As in `Plans.kt` this
 * phone begins each cut and the router ends it. A `PrayerBook` has everything:
 *
 * - the place, the plans, and `marks`: what the user has said about a single cut, such as "not this one";
 * - `made`: what this phone has done about the cut that is now. It is never given to anybody.
 *
 * The Windows program has the same document (prayer_plans.py). `merge` puts the two together: of
 * each part the one that was changed last counts, so whatever is done on one reaches the other.
 *
 * Nothing here says to the router "end it now". A cut that this phone has made and that should not
 * be any more, for whatever reason, is noticed by `PrayerRunner`, which brings the internet back. */

private const val DAY = 24 * 60
private const val MINUTE = 60L
private const val LEAST = MINUTE // seconds of a cut that are worth sending
private const val NEAR = 5 * MINUTE // cuts of one plan that are closer than this become one
private const val HANDS_OFF = 45L // seconds that the computer has to begin a cut that both know
const val LONGEST_CUT = 12 * 60 // minutes of one cut, and how far from its prayer it may begin
const val MOST_PRAYER_PLANS = 40
const val MOST_SLOTS = 20
const val MOST_PRAYER_NAME = 60
private const val MOST_KEYS = 200
private const val MOST_MARKS = 5000
private const val KEEP_MARKS = 3L // days
private const val KEEP_GONE = 400L
private const val OWN = 10
private val WAITS = listOf(1L, 1, 2, 2, 5) // minutes until a cut that failed is tried again
val NOTICES = listOf(0, 2, 5, 10) // minutes
private val ALWAYS = List(7) { true }

const val FRIDAY = "friday" // a slot
const val BY_HAND = "now" // a cut that the user began by hand
const val WHOLE_DAY = "*"

val Sky.id get() = name.lowercase()

/** One cut of a day, tied to a prayer, to sunrise, or to the clock on the wall. */
data class Slot(
    val id: String, // one of PRAYERS, FRIDAY, or anything else for one that the user has added
    val on: Boolean = true,
    val anchor: Sky? = Sky.DHUHR, // null for `clock`
    val clock: Int = 0, // minutes since midnight
    val before: Int = 10, // minutes from its beginning to the anchor. Less than 0 begins after it
    val after: Boolean = false, // do `minutes` count from the prayer, or from the beginning?
    val minutes: Int = 45,
    val days: List<Boolean> = ALWAYS, // from Monday
    val name: String = "",
    val last: String = "", // the last day of it, as 2026-03-19, or "" for always
) {
    val length get() = if (after) minutes + before else minutes
}

data class PrayerPlan(
    val slots: List<Slot> = emptyList(),
    val who: Who = Who.THESE, // for `keys` and `people`
    val keys: List<String> = emptyList(), // addresses
    val people: List<String> = emptyList(), // an address of each person who is meant with every device
    val sure: Boolean = false, // the user has said twice that protected devices are meant
    val name: String = "",
    val enabled: Boolean = true,
    val paused: Long = 0, // until then, in seconds since 1970
    val id: String = "",
    val updated: Long = 0, // milliseconds
) {
    /** Differs when it is about somebody else. */
    internal val whom get() = listOf(who, keys.sorted(), people.sorted(), sure).toString()

    /** Throws what is wrong with it. */
    fun check() {
        if (who == Who.THESE && keys.isEmpty() && people.isEmpty()) throw AppError(Text.PRAYER_NOBODY)
        val used = slots.filter { it.on }
        if (used.isEmpty()) throw AppError(Text.PRAYER_NOTHING)
        if (used.any { slot -> slot.id != FRIDAY && slot.days.none { it } }) throw AppError(Text.DAILY_NO_DAY)
        if (used.any { it.length !in 1..LONGEST_CUT || it.before !in -LONGEST_CUT..LONGEST_CUT }) throw AppError(Text.PRAYER_LENGTH, LONGEST_CUT / 60)
    }
}

/** What the user has said about one cut, or about a whole day. */
data class Mark(
    val skip: Boolean = false,
    val more: Int = 0, // minutes that it is longer
    val start: Long = 0, // for BY_HAND, in seconds since 1970
    val minutes: Int = 0,
    val at: Long = 0, // when this was said, in milliseconds
)

/** What this phone has done for a plan. */
data class Made(
    val end: Long = 0, // when the cut that it sent is over
    val parts: List<String> = emptyList(), // the keys of what that cut was for
    val keys: List<String> = emptyList(), // who was cut
    val whom: String = "",
    val tries: Int = 0,
    val again: Long = 0, // when to try again
)

/** One slot on one day. The key is like "2026-12-28/dhuhr". */
class Part(val key: String, val slot: Slot, val start: Long, val end: Long, val skipped: Boolean = false)

class PrayerCut(val start: Long, val end: Long, val parts: List<Part>)

data class PrayerBook(
    val place: Place = Place(),
    val notice: Int = 2, // minutes before a cut to say that it is coming, or 0
    val placeAt: Long = 0,
    val paused: Long = 0, // a holiday from everything until then
    val pausedAt: Long = 0,
    val plans: List<PrayerPlan> = emptyList(),
    val gone: Map<String, Long> = emptyMap(), // the ids of deleted plans, and when that was
    val marks: Map<String, Mark> = emptyMap(), // "plan/2026-12-28/dhuhr"
    val own: List<String> = emptyList(), // the devices that this program runs on, here and on the computer: never among the others
    val made: Map<String, Made> = emptyMap(),
    val told: List<String> = emptyList(), // cuts that were announced here
) {
    fun plan(id: String) = plans.firstOrNull { it.id == id }

    fun today(now: Long): LocalDate = place.wall(now).toLocalDate()

    // --- when -----------------------------------------------------------------------------------

    /** What this plan has from yesterday until so many days ahead, also what the user has skipped. */
    fun parts(plan: PrayerPlan, now: Long, ahead: Int = 1): List<Part> {
        val here = today(now)
        val fridays = plan.slots.any { it.id == FRIDAY && it.on }
        return (-1L..ahead).flatMap { n ->
            val day = here.plusDays(n)
            val friday = day.dayOfWeek.value == 5
            val whole = marks["${plan.id}/$day/$WHOLE_DAY"] ?: Mark()
            val sky by lazy { place.times(day).at }
            val found = plan.slots.filter { slot ->
                val other = slot.id == FRIDAY && !friday || slot.id == Sky.DHUHR.id && friday && fridays
                plan.enabled && slot.on && !other && (slot.id == FRIDAY || slot.days[day.dayOfWeek.value - 1]) &&
                    (slot.last.isEmpty() || "$day" <= slot.last)
            }.mapNotNull { slot ->
                val anchor = (if (slot.anchor == null) place.at(day, slot.clock) else sky[slot.anchor]) ?: return@mapNotNull null
                val start = anchor - slot.before * MINUTE
                if (start < maxOf(plan.paused, paused)) return@mapNotNull null
                val mark = marks["${plan.id}/$day/${slot.id}"] ?: Mark()
                val last = if (mark.at >= whole.at) mark else whole
                Part("$day/${slot.id}", slot, start, start + (slot.length + mark.more) * MINUTE, last.skip)
            }
            val byHand = marks["${plan.id}/$day/$BY_HAND"]?.takeIf { it.minutes > 0 }?.let {
                Part("$day/$BY_HAND", Slot(BY_HAND, name = BY_HAND), it.start, it.start + (it.minutes + it.more) * MINUTE, it.skip)
            }
            found + listOfNotNull(byHand)
        }.sortedWith(compareBy({ it.start }, { it.end }, { it.key }))
    }

    /** Those that are not over yet, the next one first. */
    fun cuts(plan: PrayerPlan, now: Long, ahead: Int = 1): List<PrayerCut> {
        val found = mutableListOf<PrayerCut>()
        for (part in parts(plan, now, ahead).filterNot { it.skipped }) {
            val before = found.lastOrNull()
            if (before != null && part.start - before.end < NEAR) {
                found[found.lastIndex] = PrayerCut(before.start, maxOf(before.end, part.end), before.parts + part)
            } else {
                found += PrayerCut(part.start, part.end, listOf(part))
            }
        }
        return found.filter { it.end > now }
    }

    fun running(plan: PrayerPlan, now: Long) = cuts(plan, now).firstOrNull { it.start <= now }

    /** The next one that has not begun, at most eight days away. */
    fun coming(plan: PrayerPlan, now: Long) = cuts(plan, now, 8).firstOrNull { it.start > now }

    /** The next prayer that the user can skip, also one that would only make a cut longer. */
    fun comingPart(plan: PrayerPlan, now: Long) = parts(plan, now, 8).firstOrNull { it.start > now && !it.skipped }

    /** When the next prayer of any plan begins, also one that the user has skipped. */
    fun nextStart(now: Long) = plans.flatMap { parts(it, now, 8) }.map { it.start }.filter { it > now }.minOrNull()

    // --- what the user does ------------------------------------------------------------------------

    /** A new plan, or a changed one. */
    fun keep(plan: PrayerPlan, at: Long): PrayerBook {
        plan.check()
        val made = plan.copy(id = plan.id.ifEmpty { newId() }, updated = at)
        if (plans.any { it.id == made.id }) return copy(plans = plans.map { if (it.id == made.id) made else it })
        if (plans.size >= MOST_PRAYER_PLANS) throw AppError(Text.PLANS_MANY, MOST_PRAYER_PLANS)
        return copy(plans = plans + made)
    }

    fun remove(id: String, at: Long) = copy(plans = plans.filter { it.id != id }, gone = gone + (id to at))

    fun set(place: Place, notice: Int, at: Long) = copy(place = place, notice = notice, placeAt = at)

    /** A holiday from all plans, or 0 to end it. */
    fun pause(until: Long, at: Long) = copy(paused = until, pausedAt = at)

    private fun mark(id: String, keys: List<String>, at: Long, change: (Mark) -> Mark) =
        copy(marks = marks + keys.map { "$id/$it" }.associateWith { change(marks[it] ?: Mark()).copy(at = at) })

    /** This prayer only, or "2026-12-28/ *" (without the space) for that whole day. Everything else goes on. */
    fun skip(id: String, key: String, on: Boolean, at: Long) = mark(id, listOf(key), at) { it.copy(skip = on) }

    /** The internet back in the middle of a cut, of one plan or of all. What has begun is over for
     * this time, and what was only joined to it still comes. */
    fun release(id: String?, now: Long, at: Long) = plans.filter { id == null || it.id == id }.fold(this) { book, plan ->
        val cut = running(plan, now) ?: return@fold book
        book.mark(plan.id, cut.parts.filter { it.start <= now }.map { it.key }, at) { it.copy(skip = true) }
    }

    /** The cut that is now ends later. */
    fun more(id: String, minutes: Int, now: Long, at: Long): PrayerBook {
        val cut = plan(id)?.let { running(it, now) } ?: return this
        val last = cut.parts.filter { it.start <= now }.maxBy { it.end }
        val longer = minutes + ((cut.end - last.end) / MINUTE).toInt()
        return mark(id, listOf(last.key), at) { it.copy(more = minOf(it.more + longer, LONGEST_CUT), skip = false) }
    }

    /** A cut by hand, for the prayer that is now. */
    fun begin(id: String, minutes: Int, now: Long, at: Long) =
        mark(id, listOf("${today(now)}/$BY_HAND"), at) { Mark(start = now, minutes = minutes) }

    // --- the same on the computer ---------------------------------------------------------------------

    /** Of each part the one that was changed last. `prefer` takes theirs of two of the same moment. */
    fun merge(theirs: PrayerBook, prefer: Boolean = false): PrayerBook {
        fun <T> later(one: T?, two: T?, at: (T) -> Long): T? =
            if (two != null && (one == null || at(two) > at(one) || prefer && at(two) == at(one))) two else one
        val gone = (gone.keys + theirs.gone.keys).associateWith { maxOf(gone[it] ?: 0, theirs.gone[it] ?: 0) }
        val plans = (plans + theirs.plans).map { it.id }.distinct().mapNotNull { id -> later(plan(id), theirs.plan(id)) { it.updated } }
            .filter { (gone[it.id] ?: -1) < it.updated }
        if (plans.size > MOST_PRAYER_PLANS) throw AppError(Text.PLANS_MANY, MOST_PRAYER_PLANS)
        val marks = (marks.keys + theirs.marks.keys).associateWith { key -> later(marks[key], theirs.marks[key]) { it.at }!! }
        val where = later(this, theirs) { it.placeAt }!!
        val pause = later(this, theirs) { it.pausedAt }!!
        return copy(
            place = where.place, notice = where.notice, placeAt = where.placeAt, paused = pause.paused, pausedAt = pause.pausedAt,
            plans = plans, gone = gone, marks = marks, own = (own + theirs.own).distinct().takeLast(OWN),
        )
    }

    /** What is different in `after`, for a question to the user. */
    fun news(after: PrayerBook): Changes {
        fun same(plan: PrayerPlan?) = plan?.copy(updated = 0)
        return Changes(
            after.plans.filter { same(plan(it.id)) != same(it) }, plans.filter { after.plan(it.id) == null },
            place != after.place || notice != after.notice, marks != after.marks || paused != after.paused,
        )
    }

    class Changes(val more: List<PrayerPlan>, val less: List<PrayerPlan>, val place: Boolean, val marks: Boolean) {
        val isEmpty get() = more.isEmpty() && less.isEmpty() && !place && !marks
    }

    fun with(own: Collection<String>) = copy(own = (this.own + own).distinct().takeLast(OWN))

    /** Without what can never matter again. */
    fun tidy(now: Long): PrayerBook {
        val old = "${today(now).minusDays(KEEP_MARKS)}"
        val ids = plans.map { it.id }.toSet()
        fun day(key: String) = key.split("/")[1]
        return copy(
            marks = marks.filterKeys { day(it) >= old && it.substringBefore("/") in ids },
            gone = gone.filterValues { it > (now - KEEP_GONE * DAY * MINUTE) * 1000 }, told = told.filter { day(it) >= old },
        )
    }

    // --- as text ------------------------------------------------------------------------------------------

    /** As both programs write it. */
    fun toMap(): Map<String, Any> = mapOf(
        "schema" to 1,
        "place" to place.run {
            mapOf(
                "city" to city?.name?.lowercase().orEmpty(), "lat" to lat, "lon" to lon, "method" to method.name.lowercase(), "asr" to asr,
                "ramadan" to ramadan, "summer" to summer.name.lowercase(), "adjust" to adjust, "notice" to notice, "updated" to placeAt,
            )
        },
        "paused" to mapOf("until" to paused, "updated" to pausedAt),
        "plans" to plans.map { plan ->
            mapOf(
                "slots" to plan.slots.map { slot ->
                    mapOf(
                        "id" to slot.id, "on" to slot.on, "anchor" to (slot.anchor?.id ?: CLOCK), "clock" to slot.clock, "before" to slot.before,
                        "end" to if (slot.after) "after" else "length", "minutes" to slot.minutes, "days" to slot.days, "name" to slot.name, "last" to slot.last,
                    )
                },
                "who" to if (plan.who == Who.THESE) "" else plan.who.name.lowercase(), "keys" to plan.keys, "people" to plan.people,
                "sure" to plan.sure, "name" to plan.name, "enabled" to plan.enabled, "paused" to plan.paused, "id" to plan.id, "updated" to plan.updated,
            )
        },
        "gone" to gone,
        "marks" to marks.mapValues { (_, one) -> mapOf("skip" to one.skip, "more" to one.more, "start" to one.start, "minutes" to one.minutes, "at" to one.at) },
        "own" to own,
    )

    /** With what only this phone needs. */
    fun toText() = toJson(
        toMap() + mapOf(
            "told" to told,
            "made" to made.mapValues { (_, one) ->
                mapOf("end" to one.end, "parts" to one.parts, "keys" to one.keys, "whom" to one.whom, "tries" to one.tries, "again" to one.again)
            },
        ),
    )

    companion object {
        private const val CLOCK = "clock"

        fun newId() = UUID.randomUUID().toString().replace("-", "").take(12)

        /** Damage means that nothing is planned: a cut that nobody can see would be worse. */
        fun of(text: String?): PrayerBook = try {
            read(JSONObject(text.orEmpty()))
        } catch (e: JSONException) {
            PrayerBook()
        } catch (e: AppError) {
            PrayerBook()
        }

        /** Strictly, because it may come through a link. Throws an `AppError`. */
        fun read(saved: JSONObject): PrayerBook = try {
            Reader.book(saved)
        } catch (e: JSONException) {
            throw AppError(Text.HANDOVER_DAMAGED)
        } catch (e: DateTimeParseException) {
            throw AppError(Text.HANDOVER_DAMAGED)
        }

        private object Reader {
            fun bad(): Nothing = throw JSONException("prayers")
            fun number(value: Any, least: Number, most: Number): Long {
                val exact = (value as? Number ?: bad()).toDouble()
                return if (exact in least.toDouble()..most.toDouble() && exact % 1.0 == 0.0) exact.toLong() else bad()
            }
            fun JSONObject.int(key: String, least: Int, most: Int) = number(get(key), least, most).toInt()
            fun JSONObject.ms(key: String) = number(get(key), 0, 1L shl 53)
            fun JSONObject.moment(key: String) = number(get(key), 0, 1L shl 33)
            fun flag(value: Any) = value as? Boolean ?: bad()
            fun JSONObject.on(key: String) = flag(get(key))
            fun text(value: Any, most: Int = MOST_PRAYER_NAME) = (value as? String)?.takeIf { it.length <= most } ?: bad()
            fun id(value: Any) = text(value, 40).takeIf { it.isNotEmpty() && it.all(Char::isLetterOrDigit) } ?: bad()
            fun day(value: String) = value.also { if ("${LocalDate.parse(it)}" != it) bad() }
            fun JSONArray.all() = (0 until length()).map(::get)
            fun JSONObject.keys(key: String) = getJSONArray(key).all().map { one -> (one as? String)?.takeIf { macKey(it) == it && oneDevice(it) } ?: bad() }
                .also { if (it.size > MOST_KEYS) bad() }
            inline fun <reified T : Enum<T>> word(value: Any): T = enumValues<T>().firstOrNull { it.name.lowercase() == value } ?: bad()
            fun <T> JSONObject.each(read: (String, Any) -> T) = keys().asSequence().toList().associateWith { read(it, get(it)) }
            fun JSONObject.degrees(key: String, most: Double) = (get(key) as? Number)?.toDouble()?.takeIf { it in -most..most } ?: bad()

            fun book(saved: JSONObject): PrayerBook {
                if (saved.get("schema") != 1) bad()
                val place = saved.getJSONObject("place")
                val paused = saved.getJSONObject("paused")
                val marks = saved.getJSONObject("marks")
                val plans = saved.getJSONArray("plans").objects().map(::plan)
                if (plans.size > MOST_PRAYER_PLANS || marks.length() > MOST_MARKS) bad()
                return PrayerBook(
                    place(place), place.int("notice", 0, 60), place.ms("updated"), paused.moment("until"), paused.ms("updated"), plans,
                    saved.getJSONObject("gone").each { id, at -> id(id); number(at, 0, 1L shl 53) },
                    marks.each { key, one -> mark(key, one as? JSONObject ?: bad()) }, saved.keys("own"),
                    saved.optJSONObject("made")?.each { _, one -> made(one as? JSONObject ?: bad()) }.orEmpty(),
                    saved.optJSONArray("told")?.all()?.map { text(it, 100) }.orEmpty(),
                )
            }

            fun place(saved: JSONObject) = Place(
                saved.get("city").let { if (it == "") null else word<City>(it) }, saved.degrees("lat", 90.0), saved.degrees("lon", 180.0),
                word(saved.get("method")), saved.int("asr", 1, 2), saved.on("ramadan"), word(saved.get("summer")),
                saved.getJSONArray("adjust").all().map { number(it, -MOST_ADJUST, MOST_ADJUST).toInt() }.also { if (it.size != PRAYERS.size) bad() },
            )

            fun slot(saved: JSONObject) = Slot(
                id(saved.get("id")), saved.on("on"), saved.get("anchor").let { if (it == CLOCK) null else word<Sky>(it) }, saved.int("clock", 0, DAY - 1),
                saved.int("before", -LONGEST_CUT, LONGEST_CUT), when (saved.get("end")) { "after" -> true; "length" -> false; else -> bad() },
                saved.int("minutes", -LONGEST_CUT, 2 * LONGEST_CUT), saved.getJSONArray("days").all().map(::flag).also { if (it.size != 7) bad() },
                text(saved.get("name")), text(saved.get("last")).also { if (it.isNotEmpty()) day(it) },
            )

            fun plan(saved: JSONObject): PrayerPlan {
                val slots = saved.getJSONArray("slots").objects().map(::slot)
                if (slots.size > MOST_SLOTS || slots.distinctBy { it.id }.size < slots.size) bad()
                val who = saved.get("who").let { if (it == "") Who.THESE else word<Who>(it).takeIf { one -> one != Who.THESE } ?: bad() }
                val plan = PrayerPlan(
                    slots, who, saved.keys("keys"), saved.keys("people"), saved.on("sure"), text(saved.get("name")), saved.on("enabled"),
                    saved.moment("paused"), id(saved.get("id")), saved.ms("updated"),
                )
                return plan.apply { check() }
            }

            fun mark(key: String, saved: JSONObject): Mark {
                val (plan, day, slot) = key.split("/").takeIf { it.size == 3 } ?: bad()
                id(plan)
                day(day)
                if (slot != WHOLE_DAY) id(slot)
                return Mark(saved.on("skip"), saved.int("more", 0, LONGEST_CUT), saved.moment("start"), saved.int("minutes", 0, LONGEST_CUT), saved.ms("at"))
            }

            fun made(saved: JSONObject) = Made(
                saved.moment("end"), saved.getJSONArray("parts").all().map { text(it, 100) }, saved.keys("keys"), saved.getString("whom"),
                saved.int("tries", 0, 10_000), saved.moment("again"),
            )
        }
    }
}

/** Where the book is kept. */
interface PrayerBooks {
    fun load(): PrayerBook
    fun save(book: PrayerBook)
}

fun PrayerBooks.edit(now: Long = System.currentTimeMillis() / 1000, change: (PrayerBook) -> PrayerBook): PrayerBook = synchronized(PrayerBooks::class.java) {
    val old = load()
    change(old).also { if (it != old) save(it.tidy(now)) }
}

/** What to tell the user. `until` is in seconds since 1970. */
class PrayerNews(val text: Text, val names: List<String> = emptyList(), val until: Long = 0, val problem: Message? = null)

/** A cut that begins in a moment. */
class Soon(val plan: PrayerPlan, val cut: PrayerCut)

/** Makes the router fit what is planned now. `linked` says whether the computer may be doing the
 * same, so that it gets a moment to come first. `cut` is `Control.cutBatch`. */
class PrayerRunner(
    private val books: PrayerBooks,
    private val clock: () -> Long,
    private val linked: () -> Boolean = { false },
    private val cut: (List<Wish>, List<Pair<List<String>, Long>>) -> Pair<List<Done>, Home>,
) {
    private class Due(val free: List<String>, val wanted: List<Triple<PrayerPlan, PrayerCut, List<String>>>, val later: Long?)

    /** `atOnce` waits neither after a problem nor for the computer. */
    private fun due(book: PrayerBook, now: Long, atOnce: Boolean): Due {
        val free = mutableListOf<String>()
        val wanted = mutableListOf<Triple<PrayerPlan, PrayerCut, List<String>>>()
        val later = mutableListOf<Long>()
        for ((id, made) in book.made) {
            val plan = book.plan(id)
            val cut = plan?.let { book.running(it, now) }
            if (made.end - now >= MINUTE / 2 && (cut == null || cut.end < made.end - MINUTE / 2 || made.whom != plan.whom)) {
                if (made.again <= now || atOnce) free += id else later += made.again
            }
        }
        val freed = free.flatMap { book.made.getValue(it).keys }.toSet()
        for (plan in book.plans) {
            var made = book.made[plan.id] ?: Made()
            if (plan.id in free || made.keys.any(freed::contains)) made = Made() // brought back together with those of another plan
            for (cut in book.cuts(plan, now, 8).take(2)) {
                val (begun, coming) = cut.parts.partition { it.start <= now }
                later += coming.map { it.start }
                val keys = begun.map { it.key }.sorted()
                if (keys.isEmpty() || cut.end - now < LEAST || made.parts.containsAll(keys) && cut.end <= made.end + MINUTE / 2) continue
                val ready = maxOf(made.again, if (linked()) handsOff(cut, begun, now) else 0)
                if (ready <= now || atOnce) wanted += Triple(plan, cut, keys) else later += ready
            }
        }
        return Due(free, wanted, later.minOrNull())
    }

    /** Until when the computer may come first. Not for a short cut, nor for the end of one. */
    private fun handsOff(cut: PrayerCut, begun: List<Part>, now: Long): Long {
        val last = begun.maxBy { it.start }
        return if (last.slot.id == BY_HAND || cut.end - cut.start < 180 || cut.end - now <= 120) 0 else last.start + HANDS_OFF
    }

    /** The cuts that begin so soon that the user is told, and that nobody was told about yet. */
    private fun soon(book: PrayerBook, now: Long): List<Pair<Long, Soon>> = if (book.notice == 0) emptyList() else {
        book.plans.mapNotNull { plan ->
            val cut = book.coming(plan, now)?.takeIf { "${plan.id}/${it.parts[0].key}" !in book.told } ?: return@mapNotNull null
            cut.start - book.notice * MINUTE to Soon(plan, cut)
        }
    }

    /** When there is something to do, or null while nothing is planned. */
    fun next(now: Long): Long? {
        val book = books.load()
        val due = due(book, now, false)
        if (due.free.isNotEmpty() || due.wanted.isNotEmpty()) return now
        return (soon(book, now).map { maxOf(it.first, now) } + listOfNotNull(due.later)).minOrNull()
    }

    /** Would `run` do anything now? */
    fun waits(atOnce: Boolean = false) = due(books.load(), clock(), atOnce).run { free.isNotEmpty() || wanted.isNotEmpty() }

    /** What to announce now. Each is given only once. */
    fun announce(): List<Soon> {
        val now = clock()
        val found = soon(books.load(), now).filter { it.first <= now }.map { it.second }
        if (found.isNotEmpty()) books.edit(now) { book -> book.copy(told = book.told + found.map { "${it.plan.id}/${it.cut.parts[0].key}" }) }
        return found
    }

    /** In one login or in none. `atOnce` is for something that the user has just done. */
    fun run(atOnce: Boolean = false): List<PrayerNews> {
        val book = books.load()
        val due = due(book, clock(), atOnce)
        if (due.free.isEmpty() && due.wanted.isEmpty()) return emptyList()
        val wishes = due.wanted.map { (plan, cut, _) -> Wish(cut.end, plan.keys, plan.people, plan.who, book.own, plan.sure) }
        val results = try {
            cut(wishes, due.free.map { id -> book.made.getValue(id).let { it.keys to it.end } }).first
        } catch (e: AppError) {
            return failed(due, e.problem)
        }
        val news = mutableListOf<PrayerNews>()
        val made = due.free.associateWith<String, Made?> { null }.toMutableMap()
        due.wanted.zip(results) { (plan, cut, begun), done ->
            made[plan.id] = Made(cut.end, begun, done.keys, plan.whom)
            for ((text, names) in listOf(Text.PRAYER_CUT to done.names, Text.PRAYER_ASLEEP to done.asleep, Text.PRAYER_GUARDED to done.guarded)) {
                if (names.isNotEmpty()) news += PrayerNews(text, names, cut.end)
            }
            if (done.problem != null) news += PrayerNews(Text.PRAYER_PROBLEM, problem = done.problem)
        }
        if (due.free.isNotEmpty()) news += PrayerNews(Text.PRAYER_FREED)
        note(made)
        return news
    }

    /** What may be over in a minute is tried again until the cut is over. After anything else this
     * one is given up, above all after a refused login: three of them lock the router. */
    private fun failed(due: Due, problem: Message): List<PrayerNews> {
        val made = books.load().made
        val tried = (due.free + due.wanted.map { it.first.id }).associateWith { made[it] ?: Made() }
        if (problem.text in PASSING) {
            note(tried.mapValues { (_, old) -> old.copy(tries = old.tries + 1, again = clock() + WAITS[minOf(old.tries, WAITS.size - 1)] * MINUTE) })
        } else {
            note(due.free.associateWith { null } + due.wanted.associate { (plan, cut, begun) -> plan.id to Made(cut.end, begun, tried.getValue(plan.id).keys, plan.whom) })
        }
        return if (tried.values.any { it.again == 0L }) listOf(PrayerNews(Text.PRAYER_PROBLEM, problem = problem)) else emptyList()
    }

    private fun note(news: Map<String, Made?>) {
        val now = clock()
        books.edit(now) { book ->
            val all = (book.made + news).mapNotNull { (id, one) -> one?.takeIf { maxOf(it.end, it.again) > now - 3600 }?.let { id to it } }.toMap()
            book.copy(made = all)
        }
    }
}
