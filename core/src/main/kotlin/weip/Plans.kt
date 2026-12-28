package weip

import java.security.MessageDigest
import java.time.Instant
import java.time.ZoneId
import java.util.UUID
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/** Cuts that begin later: once, in several periods of the day, or again and again.
 *
 * The router can end a cut by itself, but it cannot begin one in the middle of a day. So this phone
 * begins each of them, on the Wi-Fi of the home. Every cut is sent with its end, and from that
 * moment the router needs nobody: it is over on time whatever happens to the phone.
 *
 * The Windows program can have the same plans. Both work out the same moments, also the random ones,
 * and whoever comes second finds the device cut and leaves it so. */

private const val DAY = 24 * 60
private const val MINUTE = 60L
private const val FOREVER = 1L shl 32 // a moment that is no mistake is earlier
const val LEAST_GAP = 5 // minutes between two cuts of a repeated one: each is a login to the router
const val MOST_PERIODS = 6
const val MOST_PLANS = 20
private const val MOST_STOPPED = 100
private const val LEAST = 60L // seconds of a cut that are worth sending
private const val HANDS_OFF = 45L // seconds that the computer has to begin a cut that both know
private val WAITS = listOf(1L, 2, 5, 10, 15, 15, 15, 15, 30) // minutes until a cut that failed is tried again

enum class PlanKind { ONCE, HOURS, REPEAT }

enum class Round(val minutes: Int) { HOUR(60), DAY(24 * 60) }

/** Seconds since 1970. */
data class Window(val from: Long, val to: Long)

/** Times are seconds since 1970, and lengths are minutes. */
data class Plan(
    val kind: PlanKind,
    val keys: List<String>,
    val person: Boolean = false, // with every address that this person gets later
    val sure: Boolean = false, // the user has said twice that a protected device is meant
    val id: String = "",
    val at: Long = 0, // ONCE: when it begins. REPEAT: when the first round does
    val length: Int = 0, // of each cut
    val periods: List<Pair<Int, Int>> = emptyList(), // HOURS: from and to in minutes since midnight
    val days: List<Boolean> = List(7) { true }, // HOURS: the days on which a period begins, from Monday
    val times: Int = 0, // REPEAT: cuts in each round
    val per: Round = Round.HOUR,
    val gap: Int = 0, // REPEAT: between the end of a cut and the next one, or at least when `random`
    val random: Boolean = false,
    val again: Boolean = true, // REPEAT: round after round, or only one
    val last: Long = 0, // when the last cut began that is dealt with
    val both: Boolean = false, // the computer may have it too
) {
    /** Those that are not over yet, the next one first. For HOURS a week, for REPEAT this round and the next. */
    fun windows(now: Long, zone: ZoneId = ZoneId.systemDefault()): List<Window> = when (kind) {
        PlanKind.ONCE -> listOf(Window(at, at + length * MINUTE))
        PlanKind.REPEAT -> {
            val size = per.minutes * MINUTE
            val begin = if (now < at) at else at + (now - at) / size * size
            (if (again) listOf(begin, begin + size) else listOf(at)).flatMap(::spread)
        }
        PlanKind.HOURS -> {
            val today = Instant.ofEpochSecond(now).atZone(zone).toLocalDate()
            (-1L..7L).map { today.plusDays(it) }.filter { days[it.dayOfWeek.value - 1] }.flatMap { day ->
                fun moment(minute: Int) = day.atStartOfDay().plusMinutes(minute.toLong()).atZone(zone).toEpochSecond()
                periods.map { (start, end) -> Window(moment(start), moment(if (end > start) end else end + DAY)) }
            }
        }
    }.filter { it.to > now }.sortedBy { it.from }

    /** The next cut that is still to be made. It may have begun without this phone. */
    fun coming(now: Long) = windows(now).firstOrNull { it.from > last }

    /** The cut that this plan has made and that goes on now. */
    fun running(now: Long) = windows(now).firstOrNull { it.from <= minOf(now, last) }

    /** Is nothing left to do? */
    fun over(now: Long) = when (kind) {
        PlanKind.ONCE -> last >= at || windows(now).isEmpty()
        PlanKind.REPEAT -> !again && coming(now) == null
        PlanKind.HOURS -> false
    }

    /** The cuts of one round: one gap after the other, or anywhere with at least that gap. The last
     * one has its gap too, so the next round never follows at once. */
    private fun spread(begin: Long): List<Window> {
        val step = length + gap
        val free = per.minutes - times * step
        val late = List(times) { if (random) (chance(begin, it) % (free + 1)).toInt() else 0 }.sorted()
        return late.mapIndexed { n, extra -> (begin + (n * step + extra) * MINUTE).let { Window(it, it + length * MINUTE) } }
    }

    /** A number that nobody can guess without the id, and that the computer gets too. */
    private fun chance(begin: Long, number: Int) =
        MessageDigest.getInstance("SHA-256").digest("$id/$begin/$number".toByteArray()).take(7).fold(0L) { all, byte -> all shl 8 or (byte.toLong() and 0xFF) }

    /** Throws what is wrong with it. */
    fun check() {
        if (kind == PlanKind.HOURS) {
            if (periods.isEmpty()) throw AppError(Text.PERIODS_NONE)
            if (days.none { it }) throw AppError(Text.DAILY_NO_DAY)
            if (periods.any { (start, end) -> start == end }) throw AppError(Text.PERIODS_EMPTY)
            val busy = periods.sortedWith(compareBy({ it.first }, { it.second })).map { (start, end) -> start to if (end > start) end else end + DAY }
            if (busy.zipWithNext().any { (one, two) -> two.first < one.second } || busy.last().second - DAY > busy.first().first) {
                throw AppError(Text.PERIODS_OVERLAP)
            }
        } else if (length !in 1..MAX_CUT.toMinutes()) {
            throw AppError(wrongLength(MAX_CUT))
        }
        if (kind == PlanKind.REPEAT) {
            if (gap < LEAST_GAP) throw AppError(Text.REPEAT_GAP_SHORT, LEAST_GAP)
            if (times < 1 || times.toLong() * (length + gap) > per.minutes) throw AppError(Text.REPEAT_FULL, per.minutes / (length + gap))
        }
    }

    /** As the Windows program writes it. */
    internal fun toMap(): Map<String, Any> = mapOf(
        "kind" to kind.name.lowercase(), "keys" to keys, "person" to person, "sure" to sure, "id" to id, "at" to at, "length" to length,
        "periods" to periods.map { it.toList() }, "days" to days, "times" to times, "per" to per.name.lowercase(), "gap" to gap,
        "random" to random, "again" to again, "last" to last,
    )

    companion object {
        /** Strictly, because it may come through a link. Null for what makes no sense. */
        internal fun read(saved: JSONObject): Plan? = try {
            fun bad(): Nothing = throw JSONException("plan")
            fun number(value: Any, most: Long): Long {
                val exact = (value as? Number ?: bad()).toDouble()
                return if (exact in 0.0..most.toDouble() && exact % 1.0 == 0.0) exact.toLong() else bad()
            }
            fun flag(value: Any) = value as? Boolean ?: bad()
            fun JSONArray.all() = (0 until length()).map(::get)
            val periods = saved.getJSONArray("periods").all().map { pair ->
                val (start, end) = (pair as? JSONArray ?: bad()).all().takeIf { it.size == 2 } ?: bad()
                number(start, DAY - 1L).toInt() to number(end, DAY - 1L).toInt()
            }
            Plan(
                PlanKind.entries.firstOrNull { it.name.lowercase() == saved.get("kind") } ?: bad(),
                saved.getJSONArray("keys").all().map { key -> (key as? String)?.takeIf { macKey(it) == it && oneDevice(it) } ?: bad() },
                flag(saved.get("person")), flag(saved.get("sure")), (saved.get("id") as? String)?.takeIf { it.length in 1..40 } ?: bad(),
                number(saved.get("at"), FOREVER), number(saved.get("length"), MAX_CUT.toMinutes()).toInt(), periods,
                saved.getJSONArray("days").all().map(::flag).takeIf { it.size == 7 } ?: bad(), number(saved.get("times"), 1000).toInt(),
                Round.entries.firstOrNull { it.name.lowercase() == saved.get("per") } ?: bad(), number(saved.get("gap"), 10_000).toInt(),
                flag(saved.get("random")), flag(saved.get("again")), number(saved.get("last"), FOREVER), saved.optBoolean("both"),
            ).takeIf { it.keys.isNotEmpty() }?.apply { check() }
        } catch (e: JSONException) {
            null
        } catch (e: AppError) {
            null
        }
    }
}

/** How often a cut was tried, when to try it again, and when it would have been over. */
data class Tries(val count: Int, val next: Long, val to: Long)

/** All plans of this phone. */
data class Agenda(
    val plans: List<Plan> = emptyList(),
    val stopped: List<String> = emptyList(), // the ids of the last ones that the user stopped, so that the computer stops them too
    val tries: Map<String, Tries> = emptyMap(),
) {
    fun add(plan: Plan): Agenda {
        plan.check()
        if (plans.size >= MOST_PLANS) throw AppError(Text.PLANS_MANY, MOST_PLANS)
        return copy(plans = plans + plan.copy(id = UUID.randomUUID().toString().replace("-", "").take(12)))
    }

    /** Nothing of them happens any more. */
    fun stop(ids: Collection<String>) =
        copy(plans = plans.filter { it.id !in ids }, stopped = (stopped + ids).distinct().takeLast(MOST_STOPPED))

    /** Those about any of these addresses. */
    fun of(keys: Collection<String>) = plans.filter { plan -> plan.keys.any(keys::contains) }

    /** When the next cut of this device begins. */
    fun nextOf(key: String, now: Long) = of(listOf(key)).mapNotNull { plan -> plan.coming(now)?.from?.takeIf { it > now } }.minOrNull()

    internal fun ready(plan: Plan, window: Window) =
        maxOf(window.from + if (plan.both) HANDS_OFF else 0, tries[name(plan, window.from)]?.next ?: 0)

    /** Has a cut been missed that nobody was told about? */
    fun missed(now: Long) = plans.any { it.kind == PlanKind.ONCE && it.last < it.at && it.over(now) } || tries.values.any { it.to <= now }

    /** When this phone has something to do, or null without any plan. */
    fun next(now: Long): Long? = if (missed(now)) now else plans.mapNotNull { plan -> plan.coming(now)?.let { ready(plan, it) } }.minOrNull()

    /** Without what is over. */
    internal fun current(now: Long): Agenda {
        val left = plans.filterNot { it.over(now) }
        val known = left.map { it.id }.toSet()
        return copy(plans = left, tries = tries.filter { (name, one) -> one.to > now && name.substringBeforeLast("/") in known })
    }

    /** This cut was made, or will not be. */
    internal fun dealtWith(plan: Plan, start: Long) = copy(
        plans = plans.map { if (it.id == plan.id) it.copy(last = maxOf(it.last, start)) else it }, tries = tries - name(plan, start),
    )

    internal fun again(plan: Plan, window: Window, now: Long): Agenda {
        val count = count(plan, window) + 1
        val next = now + WAITS[minOf(count, WAITS.size) - 1] * MINUTE
        return copy(tries = tries + (name(plan, window.from) to Tries(count, next, window.to)))
    }

    internal fun count(plan: Plan, window: Window) = tries[name(plan, window.from)]?.count ?: 0

    // --- the same plans on the computer ---------------------------------------------------------

    /** What of it would change anything here: plans to add, and plans to stop. */
    fun news(given: Handover, now: Long): Pair<List<Plan>, List<Plan>> {
        val here = plans.map { it.id }
        val gone = (stopped + given.stopped).toSet()
        return given.plans.filter { it.id !in here && it.id !in gone && !it.over(now) } to plans.filter { it.id in given.stopped }
    }

    /** With what the computer gave. A cut that it has dealt with is not made again. */
    fun take(given: Handover, now: Long): Agenda {
        val there = given.plans.associateBy { it.id }
        val left = plans.filter { it.id !in given.stopped }.map { plan ->
            there[plan.id]?.let { plan.copy(last = maxOf(plan.last, it.last), both = true) } ?: plan
        }
        val all = left + news(given, now).first.map { it.copy(both = true) }
        if (all.size > MOST_PLANS) throw AppError(Text.PLANS_MANY, MOST_PLANS)
        return copy(plans = all, stopped = (stopped + given.stopped).distinct().takeLast(MOST_STOPPED))
    }

    /** From now on the computer may have them too. */
    fun shared() = copy(plans = plans.map { it.copy(both = true) })

    fun toText() = toJson(
        mapOf(
            "plans" to plans.map { it.toMap() + ("both" to it.both) }, "stopped" to stopped,
            "tries" to tries.mapValues { (_, one) -> listOf(one.count, one.next, one.to) },
        ),
    )

    companion object {
        private fun name(plan: Plan, start: Long) = "${plan.id}/$start"

        /** Damage means that nothing is planned: a cut that nobody can see would be worse. */
        fun of(text: String?): Agenda = try {
            val saved = JSONObject(text.orEmpty())
            val tries = saved.getJSONObject("tries")
            Agenda(
                saved.getJSONArray("plans").objects().map { Plan.read(it) ?: throw JSONException("plan") },
                saved.getJSONArray("stopped").let { list -> (0 until list.length()).map(list::getString) },
                tries.keys().asSequence().associateWith { name -> tries.getJSONArray(name).let { Tries(it.getInt(0), it.getLong(1), it.getLong(2)) } },
            )
        } catch (e: JSONException) {
            Agenda()
        } catch (e: AppError) {
            Agenda()
        }
    }
}

/** Where the agenda is kept. */
interface Agendas {
    fun load(): Agenda
    fun save(agenda: Agenda)
}

fun Agendas.edit(change: (Agenda) -> Agenda) = synchronized(Agendas::class.java) {
    val old = load()
    val new = change(old)
    if (new != old) save(new)
}

/** What to tell the user about a plan. `until` is in seconds since 1970. */
class PlanNews(val text: Text, val names: List<String> = emptyList(), val until: Long = 0, val problem: Message? = null)

/** Carries out what is due. `cut` keeps the devices of a plan offline until a moment and gives their
 * names, and `end` takes that back. */
class PlanRunner(
    private val agendas: Agendas,
    private val clock: () -> Long,
    private val cut: (Plan, Long) -> List<String>,
    private val end: (Plan, Long) -> Unit,
) {
    fun run(): List<PlanNews> {
        val news = mutableListOf<PlanNews>()
        if (agendas.load().missed(clock())) news += PlanNews(Text.PLAN_MISSED)
        agendas.edit { it.current(clock()) }
        for (plan in agendas.load().plans) {
            val window = plan.coming(clock()) ?: continue
            if (agendas.load().ready(plan, window) <= clock()) carryOut(plan, window)?.let { news += it }
        }
        agendas.edit { it.current(clock()) }
        return news
    }

    private fun carryOut(plan: Plan, window: Window): PlanNews? {
        fun done() = agendas.edit { it.dealtWith(plan, window.from) }
        if (window.to - clock() < LEAST) {
            done()
            return PlanNews(Text.PLAN_MISSED)
        }
        val names = try {
            cut(plan, window.to)
        } catch (e: AppError) {
            if (e.problem.text !in PASSING) {
                done()
                return PlanNews(Text.PLAN_PROBLEM, problem = e.problem)
            }
            val first = agendas.load().count(plan, window) == 0
            agendas.edit { it.again(plan, window, clock()) }
            return if (first) PlanNews(Text.PLAN_WAITS, problem = e.problem) else null
        }
        if (agendas.load().plans.none { it.id == plan.id }) { // stopped by the user in this very moment
            end(plan, window.to)
            return null
        }
        done()
        return if (names.isEmpty()) null else PlanNews(Text.PLAN_CUT, names, window.to)
    }

    private companion object {
        /** What may be over in some minutes, such as a phone that is not at home, where another
         * router may answer. That is noticed before the password is sent. After anything else the
         * cut is given up, above all after a refused login: three of them lock the router. */
        val PASSING = setOf(
            Text.NO_WIFI, Text.ROUTER_UNREACHABLE, Text.CERTIFICATE_CHANGED, Text.LOGIN_DUPLICATE, Text.LOGIN_CROWDED, Text.SESSION_EXPIRED,
            Text.REPLY_UNREADABLE, Text.CUT_UNCONFIRMED, Text.RESTORE_UNCONFIRMED, Text.ROUTER_CLOCK_WRONG,
        )
    }
}
