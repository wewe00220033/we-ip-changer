package weip

import java.net.HttpURLConnection
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.util.TimeZone
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import weip.FakeRouter.Companion.KID
import weip.FakeRouter.Companion.PHONE
import weip.FakeRouter.Companion.TV

private const val HOUR = 3600L
private val MONDAY = LocalDate.of(2026, 3, 2)

/** Time that knows when the clocks change. */
private class Time : Pace() {
    var at = 0L
    private var slept = 0.0
    override fun now() = slept
    override fun moment() = at + slept.toLong()
    override fun clock(): LocalDateTime = LocalDateTime.ofInstant(Instant.ofEpochSecond(moment()), ZoneId.systemDefault())
    override fun sleep(seconds: Int) { super.sleep(0); slept += seconds }
}

/** Cuts around the prayers, on a pretend router. Most of it is also in test_prayer_plans.py. */
class PrayerPlansTest {
    private val zone = TimeZone.getDefault()
    private val router = FakeRouter()
    private val pace = Time()
    private val books = FakeBooks()
    private val login = Login(router.host, FakeRouter.USER, FakeRouter.PASSWORD, null)
    private val logins = FakeLogins(login)
    private val control = Control(Sessions(logins, { it.openConnection() as HttpURLConnection }), books, FakeRouter.PHONE_IP, pace)
    private var saved: String? = null
    private val shelf = object : PrayerBooks {
        override fun load() = PrayerBook.of(saved)
        override fun save(book: PrayerBook) { saved = book.toText() }
    }
    private var away = false
    private var linked = false
    private var asked = 0
    private val runner = PrayerRunner(shelf, pace::moment, { linked }) { wishes, free ->
        asked++
        if (away) throw AppError(Text.NO_WIFI)
        control.cutBatch(wishes, free)
    }
    private val told = mutableListOf<Text>()
    private val soon = mutableListOf<Soon>()

    @Before fun follow() {
        TimeZone.setDefault(TimeZone.getTimeZone("Africa/Cairo"))
        router.clock = { LocalDateTime.ofEpochSecond(pace.moment(), 0, ZoneOffset.ofHours(2)) } // as the real one: no summer time
        pace.at = adhan(Sky.DHUHR) - 2 * HOUR
    }

    @After fun close() {
        TimeZone.setDefault(zone)
        assertNull("logged out", router.session)
        router.close()
    }

    private fun adhan(name: Sky, day: LocalDate = MONDAY) = Place().times(day).at.getValue(name)
    private fun go(moment: Long) { pace.at += moment - pace.moment() }
    private fun edit(change: (PrayerBook) -> PrayerBook) = shelf.edit(pace.moment(), change)
    private fun ms() = pace.moment() * 1000
    private fun plan(vararg slots: Slot, keys: List<String> = listOf(TV), who: Who = Who.THESE, sure: Boolean = false): PrayerPlan =
        edit { it.keep(PrayerPlan(slots.toList(), who, keys, sure = sure), ms()) }.plans.last()
    private fun problem(action: () -> Unit) = assertThrows(AppError::class.java) { action() }.problem.text
    private fun slot(name: Sky, before: Int = 10, minutes: Int = 45) = Slot(name.id, anchor = name, before = before, minutes = minutes)
    private fun shown(plan: PrayerPlan, now: Long, ahead: Int = 0) = PrayerBook(plans = listOf(plan)).cuts(plan, now, ahead).map { cut ->
        listOf(cut.start, cut.end).joinToString("-") { Place().wall(it).toLocalTime().toString() }
    }

    /** As the alarms of Android would do it. Returns the minutes from now on without internet. */
    private fun off(minutes: Int, key: String = TV) = (0 until minutes).filter {
        repeat(3) {
            while (runner.next(pace.moment())?.let { at -> at <= pace.moment() } == true) {
                soon += runner.announce()
                told += runner.run().map { it.text }
            }
            pace.at += 10
        }
        val cut = !router.allows(key, router.clock())
        pace.at += 30
        cut
    }

    // --- when ------------------------------------------------------------------------------------

    @Test fun `the same cuts as on the computer`() {
        val five = PrayerPlan(PRAYERS.map { slot(it) }, id = "a")
        assertEquals(listOf("04:44-05:29", "11:57-12:42", "15:16-16:01", "17:45-18:30", "19:02-19:47"), shown(five, adhan(Sky.FAJR) - HOUR))
        val other = listOf(Slot("dhuhr", before = 5, after = true, minutes = 20), slot(Sky.ASR, 0, 15), slot(Sky.ISHA, -15, 60))
        assertEquals(listOf("12:02-12:27", "15:26-15:41", "19:27-20:27"), shown(PrayerPlan(other, id = "a"), adhan(Sky.FAJR)))
    }

    @Test fun `friday takes the place of dhuhr`() {
        val plan = PrayerPlan(listOf(slot(Sky.DHUHR, minutes = 30), Slot(FRIDAY, before = 30, after = true, minutes = 60)), id = "a")
        assertEquals(listOf("11:57-12:27"), shown(plan, adhan(Sky.FAJR, LocalDate.of(2026, 3, 5))))
        assertEquals(listOf("11:36-13:06"), shown(plan, adhan(Sky.FAJR, LocalDate.of(2026, 3, 6))))
        val long = plan.copy(slots = listOf(slot(Sky.DHUHR, minutes = 240), plan.slots[1]))
        assertEquals("not both", listOf("11:36-13:06"), shown(long, adhan(Sky.FAJR, LocalDate.of(2026, 3, 6))))
        val usual = plan.copy(slots = listOf(plan.slots[0], plan.slots[1].copy(on = false)))
        assertEquals(listOf("11:56-12:26"), shown(usual, adhan(Sky.FAJR, LocalDate.of(2026, 3, 6))))
    }

    @Test fun `over midnight, near ones and the last day`() {
        val late = PrayerPlan(listOf(Slot("x1", anchor = null, clock = 23 * 60 + 30, before = 0, minutes = 60)), id = "a")
        assertEquals(listOf("23:30-00:30", "23:30-00:30"), shown(late, Place().at(MONDAY, 10)))
        val apart = ((adhan(Sky.ISHA) - adhan(Sky.MAGHRIB)) / 60).toInt()
        fun both(length: Int) = PrayerPlan(listOf(slot(Sky.MAGHRIB, 0, length), slot(Sky.ISHA, 0, length)), id = "a")
        assertEquals(2, shown(both(apart - 5), adhan(Sky.DHUHR)).size)
        assertEquals(1, shown(both(apart - 4), adhan(Sky.DHUHR)).size)
        val until = PrayerPlan(listOf(slot(Sky.DHUHR).copy(last = "2026-03-03", days = List(7) { it < 3 })), id = "a")
        assertEquals(listOf(1, 1, 0, 0), (0L..3L).map { shown(until, Place().at(MONDAY.plusDays(it), 60)).size })
    }

    @Test fun `what cannot be planned`() {
        val dhuhr = slot(Sky.DHUHR)
        for ((plan, text) in listOf(
            PrayerPlan(listOf(dhuhr)) to Text.PRAYER_NOBODY, PrayerPlan(keys = listOf(TV)) to Text.PRAYER_NOTHING,
            PrayerPlan(listOf(dhuhr.copy(on = false)), Who.ALL) to Text.PRAYER_NOTHING,
            PrayerPlan(listOf(dhuhr.copy(days = List(7) { false })), Who.ALL) to Text.DAILY_NO_DAY,
            PrayerPlan(listOf(dhuhr.copy(minutes = 0)), Who.ALL) to Text.PRAYER_LENGTH,
            PrayerPlan(listOf(dhuhr.copy(minutes = 721)), Who.ALL) to Text.PRAYER_LENGTH,
            PrayerPlan(listOf(dhuhr.copy(before = 5, after = true, minutes = -5)), Who.ALL) to Text.PRAYER_LENGTH,
            PrayerPlan(listOf(dhuhr.copy(before = 721)), Who.ALL) to Text.PRAYER_LENGTH,
        )) assertEquals(text, problem { PrayerBook().keep(plan, 1) })
    }

    // --- as text ------------------------------------------------------------------------------------

    @Test fun `everything is the same after it was written`() {
        val first = plan(slot(Sky.DHUHR), Slot("x1", anchor = null, clock = 5, name = "تراويح", last = "2026-03-19"))
        edit { book ->
            book.skip(first.id, "2026-03-02/dhuhr", true, 5).set(Place(null, 21.42, 39.83, Method.MAKKAH, 2, true, Summer.ON, listOf(1, 2, 3, 4, -5)), 5, 9)
                .pause(1_800_000_000, 7).remove("other", ms()).with(listOf(PHONE))
                .copy(made = mapOf(first.id to Made(5_000_000_000, listOf("a"), listOf(TV), "x", 1, 2)), told = listOf("${first.id}/2026-03-02/dhuhr"))
        }
        val book = shelf.load()
        assertEquals(listOf(first), book.plans)
        assertEquals(book, PrayerBook.of(book.toText()))
        assertFalse("made" in book.toMap() || "told" in book.toMap())
        assertEquals(PrayerBook(), PrayerBook.of("damaged"))
        assertEquals(PrayerBook(), PrayerBook.of(null))
    }

    /** What the computer writes, letter for letter (test_prayer_plans.py has the same text). */
    @Test fun `it can read what the computer writes`() {
        val book = PrayerBook.read(JSONObject(javaClass.getResource("/prayer_document.json")!!.readText()))
        assertEquals(Place(City.GIZA, method = Method.MWL, asr = 2, adjust = listOf(0, 1, -2, 0, 3)), book.place)
        assertEquals(listOf(Who.OTHERS, Who.THESE), book.plans.map { it.who })
        assertEquals(Slot("friday", before = 30, after = true, minutes = 60), book.plans[0].slots[1])
        assertEquals(Mark(true, at = 1_770_000_000_000), book.marks["plan1/2026-03-02/*"])
        assertEquals(JSONObject(javaClass.getResource("/prayer_document.json")!!.readText()).toString(), JSONObject(toJson(book.toMap())).toString())
    }

    @Test fun `what comes through a link is read strictly`() {
        plan(slot(Sky.DHUHR), slot(Sky.ASR))
        val good = toJson(shelf.load().toMap())
        PrayerBook.read(JSONObject(good))
        fun broken(value: Any?, vararg path: Any) {
            val saved = JSONObject(good)
            var place: Any = saved
            for (step in path.dropLast(1)) place = if (step is Int) (place as JSONArray).get(step) else (place as JSONObject).get(step as String)
            when (val last = path.last()) {
                is Int -> (place as JSONArray).put(last, value)
                else -> (place as JSONObject).put(last as String, value)
            }
            assertEquals("${path.toList()} $value", Text.HANDOVER_DAMAGED, problem { PrayerBook.read(saved) }.let { if (it == Text.PRAYER_NOBODY || it == Text.PRAYER_NOTHING) Text.HANDOVER_DAMAGED else it })
        }
        broken(2, "schema")
        for ((key, value) in listOf("city" to "atlantis", "lat" to 91, "lat" to true, "asr" to 3, "method" to "x", "summer" to JSONObject.NULL, "adjust" to JSONArray(listOf(0)), "adjust" to JSONArray(listOf(31, 0, 0, 0, 0)))) broken(value, "place", key)
        for ((key, value) in listOf("who" to "x", "who" to "these", "keys" to JSONArray(listOf("x")), "keys" to "x", "keys" to JSONArray(), "sure" to 1, "id" to "a/b", "id" to "", "name" to "x".repeat(61), "slots" to JSONArray(), "updated" to -1)) broken(value, "plans", 0, key)
        for ((key, value) in listOf("id" to "*", "id" to "asr", "anchor" to "noon", "minutes" to 1.5, "minutes" to "5", "clock" to 1440, "days" to JSONArray(listOf(true)), "last" to "2026-13-01", "end" to "x")) broken(value, "plans", 0, "slots", 0, key)
        broken(JSONObject(mapOf("a/b" to 1)), "gone")
        for (key in listOf("a/2026-03-02", "a/x/dhuhr", "a/2026-03-02/b/c")) broken(JSONObject(mapOf(key to JSONObject(mapOf("skip" to true, "more" to 0, "start" to 0, "minutes" to 0, "at" to 1)))), "marks")
        broken(JSONArray(listOf("x")), "own")
    }

    // --- carried out ---------------------------------------------------------------------------------

    @Test fun `a device is cut for the prayer`() {
        plan(slot(Sky.DHUHR))
        go(adhan(Sky.DHUHR) - 20 * 60)
        assertEquals((10 until 55).toList(), off(70))
        assertEquals(listOf(Text.PRAYER_CUT), told)
        assertEquals(1, soon.size)
        assertEquals(1, asked)
        val tomorrow = adhan(Sky.DHUHR, MONDAY.plusDays(1)) - 12 * 60
        assertEquals("the next thing to do is to announce it", tomorrow, runner.next(pace.moment()))
    }

    @Test fun `the computer comes first when it has the same plans`() {
        linked = true
        plan(slot(Sky.DHUHR))
        go(adhan(Sky.DHUHR) - 10 * 60)
        assertEquals(pace.moment() + 45, runner.next(pace.moment()))
        assertEquals((1 until 45).toList(), off(50))
        go(adhan(Sky.DHUHR, MONDAY.plusDays(1)) + 33 * 60 + 30)
        assertEquals("no time to wait", pace.moment(), runner.next(pace.moment()))
        plan(slot(Sky.ASR, 0, 2))
        go(adhan(Sky.ASR, MONDAY.plusDays(1)))
        assertEquals("too short to wait", pace.moment(), runner.next(pace.moment()))
        plan(slot(Sky.MAGHRIB, 0, 60), slot(Sky.MAGHRIB, -60, 2).copy(id = "x1"))
        go(adhan(Sky.MAGHRIB, MONDAY.plusDays(1)) + 60 * 60)
        assertEquals("only the short one is left", pace.moment(), runner.next(pace.moment()))
    }

    @Test fun `a phone that comes home late does what is left`() {
        plan(slot(Sky.DHUHR))
        go(adhan(Sky.DHUHR) - 10 * 60)
        away = true
        assertEquals(emptyList<Int>(), off(30))
        assertEquals("the user is told once", 1, told.count { it == Text.PRAYER_PROBLEM })
        away = false
        assertTrue(off(25).last() == 14)
        go(adhan(Sky.DHUHR, MONDAY.plusDays(1)) + 34 * 60 + 20)
        asked = 0
        assertEquals("less than a minute is left", emptyList<Int>(), off(3))
        assertEquals(0, asked)
    }

    @Test fun `several plans in one login, and the later end counts`() {
        plan(slot(Sky.DHUHR, minutes = 20))
        plan(slot(Sky.DHUHR, minutes = 40), keys = listOf(TV, KID))
        go(adhan(Sky.DHUHR) - 10 * 60)
        assertEquals((0 until 40).toList(), off(60))
        assertEquals(1, asked)
    }

    @Test fun `everyone else, and really everyone`() {
        plan(slot(Sky.DHUHR), keys = emptyList(), who = Who.OTHERS)
        books.edit { it.protect(listOf(TV), true) }
        edit { it.with(listOf(KID)) }
        go(adhan(Sky.DHUHR))
        off(1)
        val offline = router.offline()
        assertTrue(offline.isNotEmpty() && PHONE !in offline && TV !in offline && KID !in offline)
        plan(slot(Sky.DHUHR), keys = emptyList(), who = Who.ALL, sure = true)
        off(1)
        assertTrue(router.offline().containsAll(listOf(PHONE, TV, KID)))
    }

    @Test fun `a protected device does not keep the others from being cut`() {
        books.edit { it.protect(listOf(TV), true) }
        plan(slot(Sky.DHUHR), keys = listOf(TV, KID))
        go(adhan(Sky.DHUHR))
        off(2)
        assertEquals(setOf(KID), router.offline())
        assertEquals(listOf(Text.PRAYER_CUT, Text.PRAYER_GUARDED), told)
        assertEquals(Text.DEVICE_GUARDED, problem { control.cutUntil(listOf(TV), pace.moment() + 600) })
    }

    @Test fun `daily hours that cover all of it, and a part of it`() {
        control.setDaily(listOf(TV), Daily(23 * 60, 8 * 60))
        val before = router.rules.toString()
        plan(slot(Sky.FAJR))
        go(adhan(Sky.FAJR, MONDAY.plusDays(1)) - 10 * 60)
        off(2)
        assertEquals(before, router.rules.toString())
        assertEquals(listOf(Text.PRAYER_ASLEEP), told)
        val begin = Place().wall(adhan(Sky.ISHA, MONDAY.plusDays(1)))
        control.setDaily(listOf(TV), Daily(begin.hour * 60 + begin.minute, 8 * 60))
        plan(slot(Sky.ISHA))
        go(adhan(Sky.ISHA, MONDAY.plusDays(1)) - 12 * 60)
        assertEquals((2 until 60).toList(), off(60))
    }

    // --- like an alarm ---------------------------------------------------------------------------------

    @Test fun `only the next one, a whole day, and one of it back`() {
        val plan = plan(slot(Sky.DHUHR, 0, 10), slot(Sky.ASR, 0, 10), slot(Sky.ISHA, 0, 10))
        go(adhan(Sky.DHUHR) - 60)
        assertEquals("2026-03-02/dhuhr", shelf.load().comingPart(plan, pace.moment())!!.key)
        edit { it.skip(plan.id, "2026-03-02/*", true, ms()) }
        assertEquals("2026-03-03/dhuhr", shelf.load().comingPart(plan, pace.moment())!!.key)
        assertEquals(emptyList<Int>(), off(15))
        edit { it.skip(plan.id, "2026-03-02/asr", false, ms()) }
        go(adhan(Sky.ASR))
        assertEquals(10, off(15).size)
        go(adhan(Sky.ISHA))
        assertEquals(emptyList<Int>(), off(15))
        go(adhan(Sky.DHUHR, MONDAY.plusDays(1)))
        assertEquals(10, off(15).size)
    }

    @Test fun `the internet back in the middle, and what was joined to it still comes`() {
        val apart = ((adhan(Sky.ISHA) - adhan(Sky.MAGHRIB)) / 60).toInt()
        plan(slot(Sky.MAGHRIB, 0, apart), slot(Sky.ISHA, 0, 20))
        go(adhan(Sky.MAGHRIB))
        assertEquals(5, off(5).size)
        edit { it.release(null, pace.moment(), ms()) }
        assertEquals((apart - 5 until apart + 15).toList(), off(apart + 30))
        assertTrue(Text.PRAYER_FREED in told)
    }

    @Test fun `whatever stops it brings the internet back`() {
        for ((n, stop) in listOf<(PrayerBook, PrayerPlan) -> PrayerBook>(
            { book, plan -> book.remove(plan.id, ms()) }, { book, plan -> book.keep(plan.copy(enabled = false), ms()) },
            { book, _ -> book.pause(pace.moment() + HOUR, ms()) }, { book, plan -> book.keep(plan.copy(keys = listOf(KID)), ms()) },
        ).withIndex()) {
            saved = null
            val plan = plan(slot(Sky.DHUHR))
            go(adhan(Sky.DHUHR, MONDAY.plusDays(n.toLong())))
            assertEquals(listOf(0), off(1))
            edit { stop(it, plan) }
            assertEquals("$n", emptyList<Int>(), off(2))
        }
        assertEquals(setOf(KID), router.offline())
    }

    @Test fun `ending one plan leaves the other`() {
        val first = plan(slot(Sky.DHUHR), keys = listOf(TV, KID))
        plan(slot(Sky.DHUHR, minutes = 30))
        go(adhan(Sky.DHUHR))
        off(1)
        edit { it.release(first.id, pace.moment(), ms()) }
        off(1)
        assertEquals(setOf(TV), router.offline())
    }

    @Test fun `ten minutes more, and a cut by hand`() {
        val plan = plan(slot(Sky.DHUHR, 0, 20))
        go(adhan(Sky.DHUHR))
        off(5)
        edit { it.more(plan.id, 10, pace.moment(), ms()) }
        assertEquals(25, off(40).size)
        edit { it.begin(plan.id, 15, pace.moment(), ms()) }
        linked = true
        assertEquals("nobody waits for the computer", pace.moment(), runner.next(pace.moment()))
        assertEquals(15, off(30).size)
    }

    // --- when something goes wrong ----------------------------------------------------------------------

    @Test fun `a refused login is not tried again`() {
        plan(slot(Sky.DHUHR))
        plan(slot(Sky.DHUHR, minutes = 20), keys = listOf(KID))
        go(adhan(Sky.DHUHR) - 10 * 60)
        val bad = PrayerRunner(shelf, pace::moment) { _, _ -> asked++; throw AppError(Text.LOGIN_WRONG, 1) }
        repeat(60) {
            if (bad.next(pace.moment())!! <= pace.moment()) told += bad.run().map { it.text }
            pace.at += 60
        }
        assertEquals(1, asked)
        assertEquals(listOf(Text.PRAYER_PROBLEM), told)
    }

    @Test fun `bringing back is tried again`() {
        plan(slot(Sky.DHUHR))
        go(adhan(Sky.DHUHR))
        off(1)
        away = true
        edit { it.release(null, pace.moment(), ms()) }
        assertEquals(3, off(3).size)
        away = false
        assertEquals(emptyList<Int>(), runner.run(atOnce = true).let { off(3) })
    }

    @Test fun `a reply that is a login page is refused`() {
        assertEquals(Text.REPLY_UNREADABLE, problem { unwrapJson("<html><title>Login</title></html>") })
    }

    // --- the router's clock ---------------------------------------------------------------------------------

    @Test fun `a router that knows no summer time`() {
        for ((night, before) in listOf("2026-04-24" to 15, "2026-10-30" to 15, "2027-04-30" to 45, "2027-10-29" to 45)) {
            val day = LocalDate.parse(night)
            val change = Place().at(day, 0) - if (day.monthValue == 10) HOUR else 0
            assertTrue(night, Place().offset(change - 1) != Place().offset(change))
            saved = null
            val plan = plan(slot(Sky.DHUHR))
            go(change - before * 60)
            edit { it.begin(plan.id, 90, pace.moment(), ms()) }
            assertEquals(night, (0 until 90).toList(), off(100))
        }
    }

    // --- together with the computer --------------------------------------------------------------------------

    @Test fun `the last change counts, both ways the same`() {
        val plan = plan(slot(Sky.DHUHR))
        val base = shelf.load()
        val one = base.copy(marks = mapOf("${plan.id}/2026-03-02/dhuhr" to Mark(true, at = 5), "${plan.id}/2026-03-02/asr" to Mark(true, at = 9))).pause(7, 8)
        val two = base.copy(marks = mapOf("${plan.id}/2026-03-02/dhuhr" to Mark(false, 10, at = 6)), own = listOf(TV)).set(Place(City.GIZA), 2, 9)
        assertEquals(one.merge(two), two.merge(one))
        assertEquals(listOf(false, true), one.merge(two).marks.values.map { it.skip })
        val deleted = base.remove(plan.id, plan.updated + 1)
        assertEquals(emptyList<PrayerPlan>(), base.merge(deleted).plans + deleted.merge(base).plans)
        val same = base.copy(plans = listOf(plan.copy(name = "theirs")))
        assertEquals(listOf("", "theirs"), listOf(base.merge(same), base.merge(same, prefer = true)).map { it.plans[0].name })
    }

    @Test fun `the next beginning counts what is skipped`() {
        val now = Place().at(MONDAY, 12 * 60)
        val plan = PrayerPlan(listOf(Slot("asr", anchor = Sky.ASR), Slot("isha", anchor = Sky.ISHA)), keys = listOf(TV))
        val book = PrayerBook().keep(plan, 1)
        val asr = book.nextStart(now)
        assertEquals(book.coming(book.plans[0], now)!!.start, asr)
        val skipped = book.skip(book.plans[0].id, "$MONDAY/asr", true, 2)
        assertEquals("the computer has to hear of it by then", asr, skipped.nextStart(now))
        assertNull(PrayerBook().nextStart(now))
    }

    @Test fun `it knows when it has nothing to do`() {
        pace.at = Place().at(MONDAY, 12 * 60)
        assertFalse(runner.waits(true))
        shelf.edit(pace.at) { it.keep(PrayerPlan(listOf(Slot("dhuhr")), keys = listOf(TV)), 1) }
        assertTrue(runner.waits())
        linked = true
        pace.at = Place().at(MONDAY, 12 * 60 + 7) - 10 * 60 + 5
        assertEquals("the computer comes first, but not when the user waits", false to true, runner.waits() to runner.waits(true))
    }
}
