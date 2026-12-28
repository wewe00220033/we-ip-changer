package weip

import java.net.HttpURLConnection
import java.time.Duration
import java.time.LocalDateTime
import java.time.ZoneId
import java.util.Base64
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import weip.FakeRouter.Companion.KID
import weip.FakeRouter.Companion.KID_CABLE
import weip.FakeRouter.Companion.PHONE
import weip.FakeRouter.Companion.TV

private const val HOUR = 3600L

/** Cuts that begin later, on a pretend router and with a clock that costs nothing. */
class PlansTest {
    private val router = FakeRouter()
    private val pace = FakePace() // from Monday 20:00 on
    private val books = FakeBooks()
    private val login = Login(router.host, FakeRouter.USER, FakeRouter.PASSWORD, null)
    private val logins = FakeLogins(login)
    private val control = Control(Sessions(logins, { it.openConnection() as HttpURLConnection }), books, FakeRouter.PHONE_IP, pace)
    private var saved: String? = null
    private val agendas = object : Agendas {
        override fun load() = Agenda.of(saved)
        override fun save(agenda: Agenda) { saved = agenda.toText() }
    }
    private var away = false
    private var tried = 0
    private val runner = PlanRunner(agendas, ::now, { plan, until ->
        tried++
        if (away) throw AppError(Text.NO_WIFI)
        control.cutUntil(plan.keys, until, plan.person, plan.sure)
    }, { plan, until -> control.endPlanned(plan.keys, until, plan.person) })

    @Before fun follow() { router.clock = { pace.clock() } }

    @After fun close() {
        assertNull("logged out", router.session)
        router.close()
    }

    private fun seconds(moment: LocalDateTime) = moment.atZone(ZoneId.systemDefault()).toEpochSecond()
    private fun now() = seconds(pace.clock())
    private fun later(minutes: Long) { pace.start = pace.start.plusMinutes(minutes) }
    private fun add(plan: Plan): Plan { agendas.edit { it.add(plan) }; return agendas.load().plans.last() }
    private fun problem(action: () -> Unit) = assertThrows(AppError::class.java) { action() }.problem.text
    private fun once(minutes: Long = 5, length: Int = 10, vararg keys: String = arrayOf(TV)) =
        Plan(PlanKind.ONCE, keys.toList(), at = now() + minutes * 60, length = length)
    private fun hours(vararg periods: Pair<Int, Int>, days: List<Boolean> = List(7) { true }) = Plan(PlanKind.HOURS, listOf(TV), periods = periods.toList(), days = days)

    /** As the alarms of Android would do it. Returns the minutes from now on without internet. */
    private fun follow(minutes: Int, key: String = TV): List<Int> {
        val news = mutableListOf<PlanNews>()
        val off = (0 until minutes).filter {
            while (agendas.load().next(now())?.let { at -> at <= now() } == true) news += runner.run()
            val cut = !router.allows(key, pace.clock())
            later(1)
            cut
        }
        told = news.map { it.text }
        return off
    }

    private var told = emptyList<Text>()

    // --- when each cut is --------------------------------------------------------------------

    /** The same numbers are in test_plans.py. */
    @Test fun `the computer gets the same random cuts`() {
        val plan = Plan(PlanKind.REPEAT, listOf(TV), id = "0123456789ab", at = 1_772_474_400, length = 5, times = 3, gap = 10, random = true)
        val round = 1_772_474_400 + 2 * HOUR
        assertEquals(listOf(0L, 19, 42), plan.windows(round).take(3).map { (it.from - round) / 60 })
    }

    @Test fun `random cuts keep their number, length and gap`() {
        for (seed in 0 until 40) for ((times, length, gap, per) in listOf(listOf(2, 5, 20, 0), listOf(4, 5, 10, 0), listOf(3, 60, 60, 1), listOf(6, 1, 5, 0))) {
            val plan = Plan(PlanKind.REPEAT, listOf(TV), id = "$seed", at = 1000, length = length, times = times, gap = gap, per = Round.entries[per], random = true)
            val size = plan.per.minutes * 60L
            val cuts = (0 until 4).flatMap { n -> plan.windows(1000 + n * size).filter { it.from < 1000 + (n + 1) * size } }
            assertEquals("$plan", 4 * times, cuts.size)
            assertTrue(cuts.all { it.to - it.from == length * 60L })
            assertTrue("also from one round to the next", cuts.zipWithNext().all { (one, two) -> two.from - one.to >= gap * 60L })
        }
    }

    @Test fun `the periods of some days`() {
        val monday = LocalDateTime.of(2026, 3, 2, 0, 0)
        val plan = hours(22 * 60 to 60, 600 to 720, days = listOf(true, false, true, false, false, false, false))
        fun starts(at: LocalDateTime) = plan.windows(seconds(at)).map { Duration.ofSeconds(it.from - seconds(monday)).toHours() }
        assertEquals(listOf(10L, 22, 58, 70, 178, 190), starts(monday))
        assertEquals("the night that began on Monday", 22L, starts(monday.plusDays(1).plusMinutes(30)).first())
    }

    @Test fun `what cannot be planned`() {
        val repeat = Plan(PlanKind.REPEAT, listOf(TV), length = 5, times = 2, gap = 5)
        for ((plan, text) in listOf(
            hours() to Text.PERIODS_NONE, hours(600 to 600) to Text.PERIODS_EMPTY, hours(600 to 700, 690 to 720) to Text.PERIODS_OVERLAP,
            hours(1320 to 360, 300 to 400) to Text.PERIODS_OVERLAP, hours(600 to 660, days = List(7) { false }) to Text.DAILY_NO_DAY,
            once(length = 0) to Text.CUT_LENGTH, once(length = 8641) to Text.CUT_LENGTH, repeat.copy(gap = 4) to Text.REPEAT_GAP_SHORT,
            repeat.copy(times = 7) to Text.REPEAT_FULL, repeat.copy(times = 0) to Text.REPEAT_FULL,
        )) assertEquals("$plan", text, problem { Agenda().add(plan) })
        val full = (1..MOST_PLANS).fold(Agenda()) { all, _ -> all.add(hours(600 to 660)) }
        assertEquals(Text.PLANS_MANY, problem { full.add(hours(600 to 660)) })
        assertEquals(MOST_PLANS, full.plans.map { it.id }.distinct().size)
    }

    // --- carried out -------------------------------------------------------------------------

    @Test fun `a cut that begins later`() {
        add(once())
        assertEquals((5 until 15).toList(), follow(30))
        assertEquals(listOf(Text.PLAN_CUT), told)
        assertNull("nothing wakes the phone any more", agendas.load().next(now()))
        assertEquals(emptyList<Plan>(), agendas.load().plans)
    }

    @Test fun `periods come back every day`() {
        add(hours(20 * 60 + 10 to 20 * 60 + 20, 21 * 60 to 21 * 60 + 5))
        assertEquals((10 until 20) + (60 until 65), follow(90))
        later(24 * 60 - 90)
        assertEquals((10 until 20) + (60 until 65), follow(90))
    }

    @Test fun `again and again, or only once`() {
        val plan = Plan(PlanKind.REPEAT, listOf(TV), at = now(), length = 5, times = 2, gap = 10)
        add(plan)
        assertEquals((0 until 5) + (15 until 20) + (60 until 65) + (75 until 80), follow(100))
        agendas.edit { it.stop(it.plans.map { one -> one.id }) }
        add(plan.copy(at = now(), again = false))
        assertEquals((0 until 5) + (15 until 20), follow(100))
        assertEquals(emptyList<Plan>(), agendas.load().plans)
    }

    @Test fun `a phone that is not at home tries again and makes up for the rest`() {
        away = true
        add(once(0, 60))
        assertEquals(emptyList<Int>(), follow(20))
        assertEquals("told once", listOf(Text.PLAN_WAITS), told)
        assertTrue("$tried", tried in 4..6)
        away = false
        val off = follow(60)
        assertEquals("from the next try until the end", 39, off.last())
        assertTrue("$off", off.first() in 0..15)
        assertEquals(listOf(Text.PLAN_CUT), told)
    }

    @Test fun `never at home`() {
        away = true
        add(once(0, 20))
        add(hours(20 * 60 to 20 * 60 + 20))
        follow(60)
        assertEquals("each once at the beginning and once at the end", 2 to 1, told.count { it == Text.PLAN_WAITS } to told.count { it == Text.PLAN_MISSED })
        assertEquals("the next one is tomorrow", now() + 23 * HOUR, agendas.load().next(now()))
    }

    @Test fun `a phone that was off tells what it missed`() {
        add(once())
        later(60)
        assertEquals(now(), agendas.load().next(now()))
        assertEquals(listOf(Text.PLAN_MISSED), runner.run().map { it.text })
        assertNull(agendas.load().next(now()))
        assertEquals("no login for that", 0, router.count(FakeRouter.LOGIN))
    }

    @Test fun `a refused login is never tried again`() {
        logins.save(Login(router.host, FakeRouter.USER, "wrong", null))
        add(once(0, 60))
        follow(60)
        assertEquals(listOf(Text.PLAN_PROBLEM), told)
        assertEquals(1, router.failures)
    }

    @Test fun `whoever comes second changes nothing`() {
        for (ahead in listOf(-90L, 0, 90)) {
            val end = now() + 30 * 60
            assertEquals(listOf("tv"), control.cutUntil(listOf(TV), end + ahead))
            val rules = router.rules.toList()
            assertEquals("$ahead", emptyList<String>(), control.cutUntil(listOf(TV), end))
            assertEquals(rules, router.rules.toList())
            control.restore(listOf(TV))
        }
        control.cut(listOf(TV), Duration.ofHours(5))
        assertEquals("longer already", emptyList<String>(), control.cutUntil(listOf(TV), now() + 600))
        assertEquals("not a plan's cut", setOf(TV), control.endPlanned(listOf(TV), now() + 600).rows.filter { it.cut != null }.map { it.device.key }.toSet())
    }

    @Test fun `guests, protected devices and other rules are left alone`() {
        control.welcome(listOf(TV), Duration.ofHours(1))
        assertEquals(emptyList<String>(), control.cutUntil(listOf(TV), now() + 600))
        books.edit { it.protect(listOf(KID), true) }
        assertEquals(Text.DEVICE_GUARDED, problem { control.cutUntil(listOf(KID), now() + 600) })
        assertEquals(1, control.cutUntil(listOf(KID), now() + 600, sure = true).size)
        assertEquals("as good as over", emptyList<String>(), control.cutUntil(listOf(KID_CABLE), now() + 10))
        assertEquals(Text.DEVICE_GUARDED, problem { control.cutUntil(listOf(PHONE), now() + 600) })
    }

    @Test fun `a person with a device that came later`() {
        books.edit { it.rename(listOf(KID, KID_CABLE), "Kid") }
        val plan = once(0, 10, KID)
        add(plan.copy(person = true))
        runner.run()
        assertEquals(setOf(KID, KID_CABLE), router.offline(pace.clock()))
        control.endPlanned(listOf(KID), plan.at + 600, person = true)
        assertEquals(emptySet<String>(), router.offline(pace.clock()))
    }

    @Test fun `stopped while it was being sent`() {
        val plan = add(once(0, 10))
        val hasty = PlanRunner(agendas, ::now, { one, until ->
            control.cutUntil(one.keys, until).also { agendas.edit { it.stop(listOf(plan.id)) } }
        }, { one, until -> control.endPlanned(one.keys, until) })
        assertTrue(hasty.run().isEmpty())
        assertEquals(emptySet<String>(), router.offline(pace.clock()))
    }

    // --- what is kept, and the same plans on the computer -----------------------------------------

    @Test fun `nothing is lost when it is written`() {
        val all = Agenda().add(hours(600 to 660)).add(once()).add(Plan(PlanKind.REPEAT, listOf(TV), at = 5, length = 5, times = 2, gap = 9, random = true, per = Round.DAY, again = false))
        val agenda = all.copy(stopped = listOf("x"), tries = mapOf("a/5" to Tries(2, 7, 9)), plans = all.plans.map { it.copy(both = true, last = 3) })
        assertEquals(agenda, Agenda.of(agenda.toText()))
        for (damage in listOf(null, "", "[]", agenda.toText().dropLast(4), agenda.toText().replace("hours", "x"), agenda.toText().replace("660", "6600"))) {
            assertEquals("$damage", Agenda(), Agenda.of(damage))
        }
    }

    private fun handed(plans: String, stopped: String = "[]", more: String = "") =
        Handover.of(Base64.getUrlEncoder().encodeToString("""{"v":1,"names":{},"protected":[],"hubs":["$KID"],"plans":$plans,"stopped":$stopped$more}""".toByteArray()))

    /** Exactly as `plans.give()` of the Windows program writes it. */
    private val given = """{"kind": "hours", "keys": ["$TV"], "person": false, "sure": false, "id": "aabbccddeeff", "at": 0, "length": 0,
        "periods": [[600, 660]], "days": [true, true, true, true, true, true, true], "times": 0, "per": "hour", "gap": 0, "random": false,
        "again": true, "last": 1772474400.0}"""

    @Test fun `plans from the computer`() {
        val gift = handed("[$given]")
        val (more, less) = Agenda().news(gift, now())
        assertEquals(listOf(listOf(600 to 660)) to emptyList<Plan>(), more.map { it.periods } to less)
        val agenda = Agenda().take(gift, now())
        assertTrue(agenda.plans.single().run { both && last == 1_772_474_400L && id == "aabbccddeeff" })
        assertEquals("a second time nothing is new", emptyList<Plan>() to emptyList<Plan>(), agenda.news(gift, now()))
        assertEquals(agenda, agenda.take(gift, now()))
        val made = agenda.take(handed("[${given.replace("1772474400", "1772560800")}]"), now())
        assertEquals("a cut that the computer has made", 1_772_560_800, made.plans.single().last)
        assertEquals("is not forgotten through an older link", made, made.take(gift, now()))
        val stopped = handed("[]", "[\"aabbccddeeff\"]")
        assertEquals(agenda.plans, agenda.news(stopped, now()).second)
        assertEquals(emptyList<Plan>(), agenda.take(stopped, now()).plans)
        assertEquals("an old link does not bring it back", emptyList<Plan>(), agenda.take(stopped, now()).take(gift, now()).plans)
        assertEquals(setOf(KID), Book().take(gift).hubs)
        assertEquals(listOf(KID), gift.news(Book()).hubs)
        val over = given.replace("hours", "once").replace("\"at\": 0", "\"at\": 1000").replace("\"length\": 0", "\"length\": 5")
        assertEquals("what is over does not come", emptyList<Plan>(), Agenda().take(handed("[$over]"), now()).plans)
    }

    @Test fun `any website could send plans`() {
        for ((old, new) in listOf(
            "\"$TV\"" to "", TV to "x", TV to "FF:FF:FF:FF:FF:FF", "\"hours\"" to "\"x\"", "[600, 660]" to "[600, 600]", "[600, 660]" to "[600]", "[600, 660]" to "[600, 6600]",
            "[600, 660]" to "[-5, 60]", "aabbccddeeff" to "", "aabbccddeeff" to "x".repeat(41), "\"at\": 0" to "\"at\": \"0\"", "\"at\": 0" to "\"at\": 1e300", "\"at\": 0" to "\"at\": 0.5",
            "[true, " to "[", "\"person\": false" to "\"person\": 0", "\"per\": \"hour\"" to "\"per\": \"week\"", "\"gap\": 0, " to "",
        )) assertEquals("$old $new", Text.HANDOVER_DAMAGED, problem { handed("[${given.replace(old, new)}]") })
        for (stopped in listOf("[5]", "[\"\"]", "{}")) assertEquals(Text.HANDOVER_DAMAGED, problem { handed("[]", stopped) })
    }

    @Test fun `the way back to the computer`() {
        fun from(text: String) = handed("[]", more = ",\"from\":\"$text\"").from
        assertEquals("http://192.168.1.5:8080", from("http://192.168.1.5:8080"))
        for (bad in listOf("https://192.168.1.5:8080", "http://203.0.113.5:8080", "http://example.com", "http://192.168.1.5@example.com", "http://192.168.1.5:80/x", "")) assertNull(bad, from(bad))
        val agenda = Agenda().take(handed("[$given]"), now())
        val link = Handover.back("http://192.168.1.5:8080", agenda, setOf(KID))
        assertTrue(link, Regex("http://192\\.168\\.1\\.5:8080/#take=[\\w-]+").matches(link))
        val sent = JSONObject(String(Base64.getUrlDecoder().decode(link.substringAfter("take="))))
        assertEquals(setOf("plans", "stopped", "hubs", "prayers"), sent.keySet())
        val fields = JSONObject(given).keySet()
        assertEquals("only what the computer knows", fields, sent.getJSONArray("plans").getJSONObject(0).keySet())
    }

    @Test fun `the computer goes first with a plan that both have`() {
        val plan = add(once(5))
        assertEquals(plan.at, agendas.load().next(now()))
        agendas.edit { it.shared() }
        val wait = agendas.load().next(now())!! - plan.at
        assertTrue("$wait", wait in 30..60)
        assertFalse(agendas.load().missed(now()))
        assertNotEquals(plan, agendas.load().plans.single())
    }
}
