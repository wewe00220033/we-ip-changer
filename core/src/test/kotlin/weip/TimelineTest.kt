package weip

import java.net.HttpURLConnection
import java.time.LocalDateTime
import java.time.ZoneId
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import weip.FakeRouter.Companion.KID
import weip.FakeRouter.Companion.KID_CABLE
import weip.FakeRouter.Companion.PC
import weip.FakeRouter.Companion.PHONE
import weip.FakeRouter.Companion.TV

/** When a device was here: from the router's own log and from the times when the list was open. */
class TimelineTest {
    private val router = FakeRouter()
    private val pace = FakePace()
    private val books = FakeBooks()
    private val control = Control(
        Sessions(FakeLogins(Login(router.host, FakeRouter.USER, FakeRouter.PASSWORD, null)), { it.openConnection() as HttpURLConnection }),
        books, FakeRouter.PHONE_IP, pace,
    )

    init {
        router.clock = { pace.clock() }
    }

    @After fun close() {
        assertNull("logged out", router.session)
        router.close()
    }

    private val noon = LocalDateTime.of(2026, 3, 2, 12, 0)
    private val here = noon.atZone(ZoneId.systemDefault()).toEpochSecond()
    private val old = LocalDateTime.of(2010, 1, 1, 2, 0) // what the router believes right after a restart

    private fun at(minutes: Number) = noon.plusSeconds((minutes.toDouble() * 60).toLong())

    private fun line(minutes: Number, key: String? = null, joined: Boolean = false) = LogLine(at(minutes), key, joined)

    /** Times as seconds from noon in minutes. */
    private fun List<Visit>?.minutes() = orEmpty().map { (it.from - here) / 60.0 to (it.to - here) / 60.0 }

    private fun log(vararg lines: LogLine, now: Long = 0) = readLog(lines.toList(), at(now), here + now * 60)

    private fun plain(words: String) = words.filterNot { it in "\u200e\u2066\u2068\u2069" }.replace('\u00a0', ' ')

    // --- the units ----------------------------------------------------------------------------

    @Test fun `every time has one unit`() {
        val day = 86_400L
        val ages = listOf(0, 12, 59, 60, 300, 7200, 3 * day, 29 * day, 30 * day, 200 * day)
        assertEquals(listOf("0s", "12s", "59s", "1m", "5m", "2h", "3d", "29d", "1mo", "6mo"), ages.map { plain(ageText(it)) })
        val lengths = listOf(5, 60, 61, 5100, 7200, 7205, day + 7200, 45 * day)
        assertEquals(listOf("5s", "1m", "1m 1s", "1h 25m", "2h", "2h", "1d 2h", "1mo 15d"), lengths.map { plain(lastingText(it)) })
    }

    @Test fun `speeds, sizes and the signal`() {
        assertEquals(listOf("0 Kb/s", "100 Kb/s", "1.0 Mb/s", "10.0 Mb/s"), listOf(0.0, 12_500.0, 125_000.0, 1_250_000.0).map { plain(speedText(it)) })
        assertEquals(listOf("<1 MB", "3 MB", "1.2 GB"), listOf(5L, 3_000_000L, 1_234_000_000L).map { plain(sizeText(it)) })
        assertEquals("the minus stays in front, on one line", "\u2066\u200e-37\u00a0dBm\u2069", signalText(-37))
    }

    // --- from lines to times --------------------------------------------------------------------

    @Test fun `who was there before the log begins`() {
        val found = log(line(-60), line(-50, PHONE), line(-30, TV, true), line(-20, PHONE, true))
        assertEquals(listOf(-60.0 to 0.0), found.covered.minutes())
        assertEquals(listOf(-60.0 to -50.0, -20.0 to 0.0), found.there[PHONE].minutes())
        assertEquals(listOf(-30.0 to 0.0), found.there[TV].minutes())
    }

    @Test fun `lines that are there twice or missing`() {
        val found = log(line(-60, PHONE, true), line(-50, PHONE, true), line(-40, PHONE), line(-30, PHONE), line(-10, PHONE, true))
        assertEquals(listOf(-60.0 to -40.0, -10.0 to 0.0), found.there[PHONE].minutes())
    }

    @Test fun `the clock of the router is another one`() {
        val found = readLog(listOf(LogLine(at(120), PHONE, true)), at(180), here)
        assertEquals(listOf(-60.0 to 0.0), found.there[PHONE].minutes())
    }

    /** Nobody saw the time between the last line and the first one after it, and what came before
     * the router knew the time is put right before that moment. */
    @Test fun `a restart`() {
        val lines = listOf(line(-60, PHONE, true), line(-50), LogLine(old), LogLine(old.plusSeconds(30), PHONE, true), LogLine(old.plusSeconds(90)), line(-20))
        val found = readLog(lines, noon, here)
        assertEquals(listOf(-60.0 to -50.0, -21.5 to 0.0), found.covered.minutes())
        assertEquals(listOf(-60.0 to -50.0, -21.0 to 0.0), found.there[PHONE].minutes())
    }

    @Test fun `who leaves first after a restart was not there all the time since`() {
        val lines = listOf(line(-60, TV, true), LogLine(old), LogLine(old.plusSeconds(60)), line(-20), line(-10, PHONE))
        assertNull(readLog(lines, noon, here).there[PHONE])
    }

    @Test fun `two restarts in a row`() {
        val lines = listOf(
            line(-60, PHONE, true), LogLine(old), LogLine(old.plusSeconds(60), PHONE, true),
            LogLine(old), LogLine(old.plusSeconds(30), TV, true), line(-20),
        )
        val found = readLog(lines, noon, here)
        assertEquals(3, found.covered.size)
        assertEquals(listOf(-20.0 to 0.0), found.there[TV].minutes())
        assertEquals(2, found.there[PHONE]!!.size)
        assertTrue(found.there[PHONE]!!.last().to <= found.covered[1].to && found.covered[1].to <= found.covered[2].from)
    }

    // --- added up ---------------------------------------------------------------------------------

    @Test fun `short breaks are not shown`() {
        val breaks = (-55..-10 step 5).flatMap { listOf(line(it, PHONE), line(it + 0.2, PHONE, true)) }
        val lines = listOf(line(-60, PHONE, true)) + breaks + listOf(line(-5, PHONE), line(-2, PHONE, true))
        val found = Presence(0).plus(here, emptyMap(), log(*lines.toTypedArray()))
        assertEquals(listOf(-60.0 to -5.0, -2.0 to 0.0), found.joined[PHONE].minutes())
    }

    @Test fun `the log is added to what is known`() {
        val before = Presence(0).plus(here, emptyMap(), log(line(-60, PHONE, true), line(-30, TV, true), line(-10, TV)))
        // The old lines are gone, and the phone has not moved since.
        val found = before.plus(here + 3600, emptyMap(), log(line(-5), line(20, TV, true), now = 60), listOf(PHONE, TV))
        assertEquals(listOf(-60.0 to 60.0), found.covered.minutes())
        assertEquals(listOf(-60.0 to 60.0), found.joined[PHONE].minutes())
        assertEquals(listOf(-30.0 to -10.0, 20.0 to 60.0), found.joined[TV].minutes())
        assertEquals(listOf(true, false), listOf(PHONE, TV).map { found.earlier(found.visit(it)!!) })
    }

    @Test fun `what the log has lost stays unknown`() {
        val before = Presence(0).plus(here, emptyMap(), log(line(-60, PHONE, true)))
        val found = before.plus(here + 36_000, emptyMap(), log(line(500), line(550, PHONE), now = 600))
        assertEquals(listOf(-60.0 to 0.0, 500.0 to 600.0), found.covered.minutes())
        val stays = found.stays(PHONE).map { Triple((it.from - here) / 60, (it.to - here) / 60, it.joined) }
        assertEquals(listOf(Triple(-60L, 0L, true), Triple(0L, 500L, null), Triple(500L, 550L, true), Triple(550L, 600L, false)), stays)
        assertNull(found.visit(PHONE))
        assertEquals(here + 550 * 60, found.left(PHONE))
    }

    @Test fun `without a new log nothing is claimed about now`() {
        val before = Presence(0).plus(here, emptyMap(), log(line(-60, PHONE, true), line(-60, TV, true), line(-10, TV)))
        val found = before.plus(here + 7200, mapOf(PHONE to Sight.ONLINE))
        assertNull(found.visit(PHONE))
        assertNull(found.left(TV))
        assertEquals(here + 7200, found.met(PHONE))
        assertEquals(listOf(null, true, null), found.days(PHONE).single().stays.map { it.joined })
    }

    @Test fun `looks that follow each other are one`() {
        var found = Presence(0)
        for ((seconds, sight) in listOf(0 to Sight.ONLINE, 10 to Sight.BUSY, 70 to Sight.ONLINE, 400 to Sight.ONLINE, 420 to Sight.AWAY, 430 to Sight.AWAY)) {
            found = found.plus(here + seconds, mapOf(PHONE to sight, TV to Sight.AWAY))
        }
        val looks = listOf(Sighting(here, here + 70, Sight.BUSY), Sighting(here + 400, here + 400, Sight.ONLINE), Sighting(here + 420, here + 430, Sight.AWAY))
        assertEquals(mapOf(PHONE to looks), found.seen)
    }

    @Test fun `what is kept stays small, and damage is only a new beginning`() {
        var found = Presence(0)
        for (n in 0 until 700) found = found.plus(here + n * 600, mapOf(PHONE to Sight.ONLINE))
        assertEquals(300, found.seen[PHONE]!!.size)
        assertEquals("a month is enough", setOf(TV), found.plus(here + 40 * 86_400, mapOf(TV to Sight.ONLINE)).seen.keys)
        val known = Presence(0).plus(here, mapOf(PHONE to Sight.BUSY), log(line(-60, PHONE, true)))
        val text = known.toText("r")
        assertEquals(known, Presence.of(text, "r").copy(now = here))
        for (damage in listOf(null, "", "[]", "{}", text.dropLast(3), text.replace(",2]", ",7]"), """{"router":"r","covered":5}""")) {
            assertEquals("$damage", Presence(0), Presence.of(damage, "r"))
        }
        assertEquals("another router", Presence(0), Presence.of(text, "other"))
        assertEquals("nothing from later", listOf(Sighting(here - 9000, here - 9000, Sight.ONLINE)), known.plus(here - 9000, mapOf(PHONE to Sight.ONLINE)).seen[PHONE])
    }

    @Test fun `a report ends every day at midnight`() {
        val found = Presence(0).plus(here, emptyMap(), log(line(-15 * 60, PHONE, true), line(-60, PHONE)))
        val (today, before) = found.days(PHONE)
        assertEquals(listOf(false, true), today.stays.map { it.joined })
        assertEquals(listOf(11 * 3600L, 3 * 3600L), listOf(today.joined, before.joined))
        assertEquals(listOf(true, null), before.stays.map { it.joined })
        assertEquals("the day is complete", 24 * 3600L, before.stays.sumOf { it.to - it.from })
    }

    // --- with a router ------------------------------------------------------------------------------

    private fun Home.said(key: String) = glance(row(key)!!).map { it.hint to it.value.toLong() }

    private fun ago(minutes: Long) = pace.clock().minusMinutes(minutes)

    private fun later(seconds: Long) { pace.start = pace.start.plusSeconds(seconds) }

    private fun host(mac: String) = router.hosts.first { it.mac == mac }

    @Test fun `the list reads the log once and only reads`() {
        router.join(PHONE, at = ago(90))
        val home = control.look()
        assertEquals(listOf(Hint.OVER to 5400L), home.said(PHONE))
        assertEquals("there all the time", listOf(Hint.OVER to 5400L), home.said(TV))
        assertEquals("by cable", listOf(Hint.HERE to 0L), home.said(PC))
        assertEquals(emptyList<Any>(), home.said(KID))
        assertEquals(listOf("GET"), router.calls.filter { it.path == FakeRouter.LOG }.map { it.method })
        control.cut(listOf(TV), null)
        assertEquals("also with a cut", 2, router.calls.count { it.path == FakeRouter.LOG })
    }

    @Test fun `when a device left`() {
        router.join(PHONE, at = ago(180))
        router.join(TV, at = ago(120))
        assertEquals(listOf(Hint.ON to 7200L), control.look().said(TV))
        router.join(TV, on = false)
        host(TV).active = false
        host(PC).active = false
        later(7200)
        val home = control.look()
        assertEquals("from the router, to the second", listOf(Hint.LEFT to 7200L), home.said(TV))
        assertEquals("only seen here", listOf(Hint.LAST to 7200L), home.said(PC))
        assertEquals(listOf(false, true, false, null), home.presence!!.days(TV).first().stays.map { it.joined })
        assertEquals(emptyList<Stay>(), home.presence!!.days(PC).first().stays)
    }

    @Test fun `the list is slower than the log`() {
        router.join(TV, at = ago(60))
        router.join(TV, on = false)
        later(20)
        control.look() // it still counts as online there
        host(TV).active = false
        later(280)
        assertEquals(listOf(Hint.LEFT to 300L), control.look().said(TV))
    }

    @Test fun `one that left the Wi-Fi and was there by cable later`() {
        router.join(TV, at = ago(60))
        router.join(TV, on = false)
        later(3600)
        control.look() // online, whatever the log says
        host(TV).active = false
        later(600)
        assertEquals(listOf(Hint.LAST to 600L), control.look().said(TV))
    }

    @Test fun `busy and idle, and a person like the most active device`() {
        val before = control.look()
        router.move("LAN1", down = 3_000_000)
        later(10)
        val home = control.measure(before)
        assertEquals(listOf(Hint.BUSY to 300_000L), home.said(PC))
        assertEquals("the log is not read again", 1, router.calls.count { it.path == FakeRouter.LOG })
        assertEquals(Sight.BUSY, home.presence!!.seen[PC]!!.last().sight)
        val (pc, kid, cable) = listOf(PC, KID, KID_CABLE).map { home.row(it)!! }
        assertEquals(Hint.BUSY, home.glance(listOf(cable, kid, pc)).first().hint)
        assertEquals("one of them is there", Hint.HERE, home.glance(listOf(kid, cable)).first().hint)
        later(300)
        assertEquals(listOf(Hint.IDLE to 300L), control.look().said(PC))
    }

    @Test fun `the list works without the log`() {
        val problems = listOf({ router.journalLevel = null }, { router.journalLevel = "Error" }, { router.journalLevel = "Debug"; router.clockStatus = "Unsynchronized" })
        router.join(PHONE, at = ago(60))
        for ((n, problem) in problems.withIndex()) {
            problem()
            val home = control.look()
            assertEquals(5, home.rows.size)
            assertEquals(emptyList<Visit>(), home.presence!!.covered)
            assertNotNull(home.presence!!.met(PHONE))
            assertEquals("not worth another login", n + 1, router.count(FakeRouter.LOGIN))
        }
    }

    @Test fun `damaged lines and names with signs`() {
        router.journal += listOf(
            "half a line", "2026-13-02 12:00:00|a|b|c", "",
            "2026-03-02 19:00:00|User Level|Notice|Sam&#39;s phone ${TV.lowercase()} is connected.",
            "2026-03-02 18:00:00|User Level|Informational|admin login success",
        )
        assertEquals(listOf(Hint.ON to 3600L), control.look().said(TV))
    }

    // --- the same person? -----------------------------------------------------------------------------

    /** Both have the same name on the router, but the user has said who they are. */
    @Test fun `two phones of one model are not mixed up`() {
        router.hosts += FakeRouter.Host("00:00:5E:00:53:21", "tv", "192.168.1.40", active = false)
        val two = "00:00:5E:00:53:21"
        assertEquals("tv", control.look().row(TV)!!.looksLike)
        books.book = Book(names = mapOf(TV to "Sam"))
        assertEquals("the other one is still nobody's", "tv", control.look().row(TV)!!.looksLike)
        books.book = Book(names = mapOf(TV to "Sam", two to "Kim"))
        assertEquals(listOf(null, null), control.look().run { listOf(TV, two).map { row(it)!!.looksLike } })
        books.book = Book(names = mapOf(TV to "Sam"), guarded = setOf(two))
        assertNull(control.look().row(TV)!!.looksLike)
        books.book = Book(names = mapOf(KID to "desktop"))
        assertNull("a name of the user is no likeness", control.look().row(PC)!!.looksLike)
    }
}
