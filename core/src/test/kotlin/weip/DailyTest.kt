package weip

import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.HttpURLConnection
import java.net.InetAddress
import java.time.Duration
import java.time.LocalDateTime
import kotlin.concurrent.thread
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import weip.FakeRouter.Companion.GUEST
import weip.FakeRouter.Companion.KID
import weip.FakeRouter.Companion.KID_CABLE
import weip.FakeRouter.Companion.LAN
import weip.FakeRouter.Companion.PC
import weip.FakeRouter.Companion.PHONE
import weip.FakeRouter.Companion.TV

/** Hours that come back every week, together with cuts; the guest network; the DNS of the home. */
class DailyTest {
    private val router = FakeRouter()
    private val pace = FakePace() // from Monday 20:00 on
    private val books = FakeBooks()
    private val asked = mutableListOf<String>()
    private var dnsAnswers = true
    private var error = Duration.ZERO // how wrong the router's clock is
    private val hour = Duration.ofHours(1)
    private val monday: LocalDateTime = LocalDateTime.of(2026, 3, 2, 0, 0)

    private val night = Daily(22 * 60, 6 * 60)
    private val late = Daily(23 * 60, 7 * 60)
    private val school = listOf(true, true, true, true, false, false, true) // nights before a school day
    private val control = Control(
        Sessions(FakeLogins(Login(router.host, FakeRouter.USER, FakeRouter.PASSWORD, null)), { it.openConnection() as HttpURLConnection }),
        books, FakeRouter.PHONE_IP, pace, { asked += it; dnsAnswers },
    )

    @Before fun follow() { router.clock = { pace.clock().plus(error) } }

    @After fun close() {
        assertNull("logged out", router.session)
        router.close()
    }

    private fun problem(action: () -> Unit) = assertThrows(AppError::class.java) { action() }.problem.text

    private fun later(time: Duration) { pace.start = pace.start.plus(time) }

    private fun names() = router.rules.toList().associate { it["RuleName"].toString() to router.macsOf(it).toSet() }

    private fun rule(name: String) = Rule("1", name, emptyList(), emptyList())

    // --- the hours themselves ------------------------------------------------------------

    /** Every minute of two weeks, against a plain reading of what the user asked for. */
    @Test fun `the router keeps exactly these hours`() {
        val some = listOf(school, List(7) { it == 6 }, List(7) { it == 0 })
        val all = listOf(night, Daily(0, 6 * 60), Daily(20 * 60, 0), Daily(23 * 60 + 59, 1), Daily(361, 360)) +
            listOf(1320 to 360, 0 to 360, 1200 to 0).flatMap { (start, end) -> some.map { Daily(start, end, it) } }
        for (daily in all) {
            assertTrue("$daily", daily.possible)
            assertEquals(daily, Daily.read(daily.written))
            router.rules.clear()
            control.setDaily(listOf(TV), daily)
            val wanted = BooleanArray(16 * 24 * 60)
            for (day in 0 until 16) if (daily.days[day % 7]) {
                val begin = day * 24 * 60 + daily.start
                for (minute in begin until begin + Math.floorMod(daily.end - daily.start, 24 * 60)) if (minute < wanted.size) wanted[minute] = true
            }
            for (minute in 7 * 24 * 60 until 15 * 24 * 60) {
                val now = monday.plusMinutes(minute.toLong())
                val last = now.hour == 23 && now.minute == 59 // no rule can allow this one
                assertEquals("$daily at $now", wanted[minute], daily.offAt(now))
                assertEquals("$daily at $now", wanted[minute] || last, !router.allows(TV, now))
            }
        }
    }

    @Test fun `what does not fit in a rule`() {
        for (daily in listOf(Daily(840, 1020), Daily(0, 0), Daily(600, 600), Daily(1320, 360, List(7) { false }), Daily(0, 1439), Daily(1, 2))) {
            assertFalse("$daily", daily.possible)
            assertNull(Daily.read(daily.written))
        }
    }

    @Test fun `another time zone means the same moments`() {
        for (minutes in listOf(-120, -60, 0, 60, 180)) for (daily in listOf(night, Daily(1320, 360, school), Daily(30, 0, school))) {
            val moved = daily.shifted(minutes)
            assertEquals(daily, moved.shifted(-minutes))
            if (!daily.possible || !moved.possible) continue
            for (minute in 0L until 7 * 24 * 60) {
                val now = monday.plusMinutes(minute)
                assertEquals("$daily $minutes $now", daily.offAt(now), moved.offAt(now.plusMinutes(minutes.toLong())))
            }
        }
    }

    @Test fun `names are those of the Windows program`() {
        assertEquals("weip-daily-2200-0600-1111111", dailyRule(listOf(TV), night).name)
        val cut = cutRule(Use.HOME, listOf(TV), monday, LocalDateTime.of(2026, 3, 3, 1, 30), Daily(1320, 360, school))
        assertEquals("weip-home-202603030130-daily-2200-0600-1111001", cut.name)
        assertEquals(listOf(Use.HOME, LocalDateTime.of(2026, 3, 3, 1, 30), Daily(1320, 360, school)), listOf(cut.use, cut.until, cut.daily))
        val hours = rule("weip-daily-2200-0600-1111111")
        assertEquals(listOf(Use.DAILY, null, night), listOf(hours.use, hours.until, hours.daily))
        for (other in listOf(
            "weip-daily-1400-1700-1111111", "weip-daily-2260-0600-1111111", "weip-daily-2200-0600-111111", "weip-daily-", "weip-",
            "weip-dev-open-daily-1400-1700-1111111", "weip-dev-open-", "weip-dev-opendaily-2200-0600-1111111",
            "x-weip-daily-2200-0600-1111111", "weip-daily-2200-0600-1111111-daily-2200-0600-1111111",
        )) assertNull(other, rule(other).use)
    }

    // --- on the router ---------------------------------------------------------------------

    @Test fun `hours for a person with the phone off`() {
        val home = control.setDaily(listOf(KID, KID_CABLE), night)
        assertEquals(mapOf("weip-daily-2200-0600-1111111" to setOf(KID, KID_CABLE)), names())
        val row = home.row(KID)!!
        assertEquals(night, row.daily)
        assertTrue(!row.resting && row.cut == null && row.otherRule == null)
        for (day in 0L until 10) {
            val evening = monday.plusDays(day).withHour(23)
            assertEquals(setOf(KID, KID_CABLE), router.offline(evening))
            assertEquals(setOf(KID, KID_CABLE), router.offline(evening.plusHours(5)))
            assertEquals(emptySet<String>(), router.offline(evening.minusHours(2)))
            assertEquals(emptySet<String>(), router.offline(evening.plusHours(8)))
        }
        later(hour.multipliedBy(3))
        assertTrue(control.look().row(KID)!!.resting)
        later(hour.multipliedBy(8))
        assertFalse(control.look().row(KID)!!.resting)
    }

    @Test fun `a cut goes first and the hours come back`() {
        control.setDaily(listOf(TV), night)
        val row = control.cut(listOf(TV), hour).row(TV)!!
        assertEquals(mapOf("weip-dev-202603022100-daily-2200-0600-1111111" to setOf(TV)), names())
        assertTrue(row.cut != null && row.daily == night)
        // Even if the app is never opened again this week: the cut ends, and the hours are kept.
        val start = monday.withHour(20)
        assertFalse(router.allows(TV, start.plusMinutes(59)))
        assertTrue(router.allows(TV, start.plusMinutes(61)))
        for (day in 0L until 6) assertFalse(router.allows(TV, start.plusDays(day).plusHours(3)))
        later(hour.plusMinutes(1))
        control.look()
        assertEquals(mapOf("weip-daily-2200-0600-1111111" to setOf(TV)), names())
    }

    @Test fun `restoring ends only the cut`() {
        control.setDaily(listOf(TV, PC), night)
        control.cut(listOf(TV, PC), null)
        control.restore(listOf(TV))
        assertEquals(
            mapOf("weip-daily-2200-0600-1111111" to setOf(TV), "weip-dev-open-daily-2200-0600-1111111" to setOf(PC)), names(),
        )
        control.restoreAll()
        assertEquals(mapOf("weip-daily-2200-0600-1111111" to setOf(TV, PC)), names())
    }

    @Test fun `the whole home with different hours`() {
        control.setDaily(listOf(TV), night)
        control.setDaily(listOf(PC), late)
        val hours = mapOf("weip-daily-2200-0600-1111111" to setOf(TV), "weip-daily-2300-0700-1111111" to setOf(PC))
        val everyone = router.hosts.map { it.mac }.toSet()
        for (all in listOf(false, true)) {
            val home = if (all) control.cutAll(hour) else control.cutOthers(hour)
            assertEquals(if (all) everyone else everyone - PHONE, router.offline())
            assertEquals(all, home.allCut)
            assertEquals(emptyList<String>(), home.leftOut)
            assertEquals(3, router.rules.size)
            later(hour.plusMinutes(1))
            control.look()
            assertEquals(hours, names())
        }
        control.cutOthers(null)
        control.restoreHome()
        assertEquals(hours, names())
        // Whoever is left out of the next cut keeps the hours.
        control.cutOthers(null)
        books.edit { it.protect(listOf(TV), true) }
        control.cutOthers(null)
        assertEquals(setOf(TV), names()["weip-daily-2200-0600-1111111"])
    }

    @Test fun `hours behind a cut that is under way`() {
        val rest = router.hosts.map { it.mac }.toSet() - PHONE
        control.cutOthers(hour)
        control.setDaily(listOf(TV), night)
        val both = "weip-home-202603022100-daily-2200-0600-1111111"
        assertEquals(mapOf("weip-home-202603022100" to rest - TV, both to setOf(TV)), names())
        control.setDaily(listOf(PC), night) // joins, and nobody is lost
        assertEquals(setOf(TV, PC), names()[both])
        control.setDaily(listOf(TV, PC), null)
        assertEquals(mapOf("weip-home-202603022100" to rest), names())
        control.restoreHome()
        assertTrue(router.rules.isEmpty())
    }

    @Test fun `changing and removing`() {
        control.setDaily(listOf(TV, PC), night)
        control.setDaily(listOf(TV), late)
        assertEquals(mapOf("weip-daily-2200-0600-1111111" to setOf(PC), "weip-daily-2300-0700-1111111" to setOf(TV)), names())
        control.setDaily(listOf(PC), null)
        control.setDaily(listOf(TV), null)
        control.setDaily(listOf(TV), null)
        assertTrue(router.rules.isEmpty())
    }

    @Test fun `guests, own devices and wrong hours are refused`() {
        control.setDaily(listOf(TV), night)
        assertEquals(Text.GUEST_DAILY, problem { control.welcome(listOf(TV), hour) })
        control.welcome(listOf(PC), hour)
        val before = names()
        assertEquals(Text.DAILY_GUEST, problem { control.setDaily(listOf(PC), night) })
        assertEquals(Text.DEVICE_GUARDED, problem { control.setDaily(listOf(PHONE), night) })
        assertEquals(Text.DAILY_MIDNIGHT, problem { control.setDaily(listOf(KID), Daily(840, 1020)) })
        router.clockStatus = "Unsynchronized"
        assertEquals(Text.ROUTER_CLOCK_WRONG, problem { control.setDaily(listOf(KID), night) })
        assertEquals(before, names())
        router.clockStatus = "Synchronized"
        control.setDaily(listOf(PHONE), night, sure = true)
        control.setDaily(listOf(PHONE), null) // giving the internet back needs no second yes
        assertEquals(before, names())
    }

    @Test fun `own hours are no broken line`() {
        control.setDaily(listOf(PHONE), night, sure = true)
        assertFalse(control.isCut())
        later(hour.multipliedBy(3))
        assertTrue(control.isCut())
    }

    @Test fun `a router in another time zone`() {
        for ((minutes, times) in listOf(0L to "2200-0600", 3L to "2200-0600", -60L to "2100-0500", 120L to "0000-0800")) {
            router.rules.clear()
            error = Duration.ofMinutes(minutes)
            val home = control.setDaily(listOf(TV), night)
            assertEquals(setOf("weip-daily-$times-1111111"), names().keys)
            assertEquals(night, home.hours(home.row(TV)!!))
        }
        router.rules.clear()
        error = Duration.ofMinutes(-60) // there it would end at 23:00
        assertEquals(Text.DAILY_CLOCK, problem { control.setDaily(listOf(TV), Daily(1320, 0)) })
        assertEquals(Text.DAILY_MIDNIGHT, problem { control.setDaily(listOf(TV), Daily(840, 1020)) })
    }

    // --- the clocks go forward and back ----------------------------------------------------

    /** Summer time is on this phone only. The router's clock never has it. */
    private fun summer(minutes: Long) { error = Duration.ofMinutes(-minutes) }

    @Test fun `daily hours stay the same when the clocks change`() {
        val some = Daily(22 * 60, 6 * 60, school)
        control.setDaily(listOf(TV), some)
        for ((minutes, name) in listOf(60L to "2100-0500", 0L to "2200-0600", 60L to "2100-0500")) {
            summer(minutes)
            repeat(2) { // once is enough
                val home = control.look()
                assertEquals(mapOf("weip-daily-$name-1111001" to setOf(TV)), names())
                assertEquals(some, home.hours(home.row(TV)!!))
                assertFalse(home.row(TV)!!.drifted)
            }
        }
    }

    /** The new hours of one device are the old ones of another. */
    @Test fun `each kind of hours and each device`() {
        control.setDaily(listOf(TV), night)
        control.setDaily(listOf(PC), Daily(21 * 60, 5 * 60))
        control.setDaily(listOf(KID), night)
        summer(60)
        repeat(2) {
            control.look()
            assertEquals(mapOf("weip-daily-2100-0500-1111111" to setOf(TV, KID), "weip-daily-2000-0400-1111111" to setOf(PC)), names())
        }
    }

    @Test fun `the computer was first`() {
        control.setDaily(listOf(TV), night)
        val before = books.hours
        summer(60)
        control.look()
        books.hours = before // as in another program, which has not looked yet
        repeat(2) {
            control.look()
            assertEquals(setOf("weip-daily-2100-0500-1111111"), names().keys)
        }
        summer(0)
        control.look()
        assertEquals(setOf("weip-daily-2200-0600-1111111"), names().keys)
    }

    @Test fun `a cut ends before the hours move`() {
        control.setDaily(listOf(TV), night)
        control.cut(listOf(TV), hour)
        summer(60)
        assertFalse(control.look().row(TV)!!.drifted)
        assertEquals(setOf("weip-dev-202603022100-daily-2200-0600-1111111"), names().keys)
        control.restore(listOf(TV))
        assertEquals(setOf("weip-daily-2100-0500-1111111"), names().keys)
    }

    @Test fun `hours that do not fit on the other clock`() {
        control.setDaily(listOf(TV), Daily(22 * 60, 30))
        summer(60)
        fun writes() = listOf("create", "update").sumOf { router.count(FakeRouter.RULES, it) }
        val before = writes()
        val home = control.look()
        assertEquals("the router is not even asked", before, writes())
        assertTrue(home.row(TV)!!.drifted && control.follow(home).row(TV)!!.drifted)
        assertEquals("still as it was", setOf("weip-daily-2200-0030-1111111"), names().keys)
        summer(0)
        assertFalse(control.look().row(TV)!!.drifted)
        summer(60)
        control.look()
        val new = control.setDaily(listOf(TV), Daily(23 * 60, 90)) // exactly what the router has
        assertFalse(new.row(TV)!!.drifted)
        assertEquals(Daily(23 * 60, 90), new.hours(new.row(TV)!!))
    }

    @Test fun `a wrong clock moves nothing`() {
        for (minutes in listOf(15L, -15L, 180L, 600L, -300L)) {
            summer(0)
            control.setDaily(listOf(TV), night)
            summer(minutes)
            assertFalse(control.look().row(TV)!!.drifted)
            assertEquals("$minutes", setOf("weip-daily-2200-0600-1111111"), names().keys)
            summer(60)
            control.look() // and what was meant is still known
            assertEquals("$minutes", setOf("weip-daily-2100-0500-1111111"), names().keys)
        }
    }

    @Test fun `the open list writes nothing`() {
        control.setDaily(listOf(TV), night)
        val home = control.look()
        summer(60)
        control.follow(home)
        assertEquals(setOf("weip-daily-2200-0600-1111111"), names().keys)
        control.look()
        assertEquals(setOf("weip-daily-2100-0500-1111111"), names().keys)
    }

    @Test fun `a router that does not take them is asked again`() {
        control.setDaily(listOf(TV), night)
        summer(60)
        router.ignored += "update"
        val home = control.look() // the list itself is fine
        assertTrue(home.row(TV)!!.drifted)
        assertEquals(setOf("weip-daily-2200-0600-1111111"), names().keys)
        router.ignored.clear()
        assertFalse(control.look().row(TV)!!.drifted)
        assertEquals(setOf("weip-daily-2100-0500-1111111"), names().keys)
    }

    @Test fun `damaged notes count as unknown`() {
        for (damage in listOf("", "[]", "{", """{"a":1}""", """{"a":["x"]}""")) {
            summer(0)
            control.setDaily(listOf(TV), night)
            books.hours = damage
            summer(60)
            control.look()
            assertEquals("nobody knows what was meant", setOf("weip-daily-2200-0600-1111111"), names().keys)
            summer(0)
            control.look()
            assertEquals(setOf("weip-daily-2300-0700-1111111"), names().keys)
        }
    }

    @Test fun `no notes without hours`() {
        control.look()
        assertNull(books.hours)
        control.setDaily(listOf(TV), night)
        control.setDaily(listOf(TV), null)
        assertEquals("{}", books.hours)
    }

    @Test fun `a full router loses nothing`() {
        control.setDaily(listOf(TV), night)
        router.maxRules = 1
        control.cut(listOf(TV), hour) // takes the place of its own rule
        control.restore(listOf(TV))
        control.setDaily(listOf(TV), late)
        assertEquals(Text.RULES_FULL, problem { control.setDaily(listOf(PC), night) })
        assertEquals(mapOf("weip-daily-2300-0700-1111111" to setOf(TV)), names())
    }

    @Test fun `a lost answer, and a request without effect`() {
        router.lostReplies += "create"
        control.setDaily(listOf(TV), night)
        assertEquals(setOf(TV), names()["weip-daily-2200-0600-1111111"])
        router.ignored += "create"
        assertEquals(Text.CUT_UNCONFIRMED, problem { control.setDaily(listOf(PC), late) })
    }

    @Test fun `a forgotten device with hours stays in sight`() {
        control.setDaily(listOf(TV), night)
        router.hosts.removeIf { it.mac == TV }
        books.edit { it.forget(listOf(TV)) }
        assertEquals(night, control.look().row(TV)!!.daily)
    }

    // --- the guest network -------------------------------------------------------------------

    @Test fun `the guest network is only switched`() {
        val before = router.guest!!
        control.switchGuestWifi(true)
        assertEquals(before + ("Enable" to true), router.guest)
        assertTrue(control.guestWifi().on)
        control.switchGuestWifi(false)
        control.switchGuestWifi(false)
        assertEquals(before, router.guest)
        assertEquals(2, router.count(GUEST))
        assertFalse("guest-key-1" in control.guestWifi().toString())
    }

    @Test fun `a guest network for everybody is never turned on`() {
        val good = router.guest!!
        for ((mode, key, text) in listOf(
            Triple("None", "", Text.GUEST_WIFI_OPEN), Triple("Basic", "guest-key-1", Text.GUEST_WIFI_WEAK),
            Triple("11i", "short", Text.GUEST_WIFI_WEAK), Triple("11i", "", Text.GUEST_WIFI_WEAK),
        )) {
            router.guest = good + mapOf("SecMode" to mode, "WpaPreSharedKey" to key)
            val writes = router.count(GUEST)
            assertEquals(text, problem { control.switchGuestWifi(true) })
            assertEquals(writes, router.count(GUEST))
            router.guest = router.guest!! + ("Enable" to true) // but it can be turned off
            control.switchGuestWifi(false)
            assertEquals(listOf(false, mode), listOf(router.guest!!["Enable"], router.guest!!["SecMode"]))
        }
    }

    @Test fun `a guest network that does something else`() {
        router.fault = "opens"
        assertEquals(Text.GUEST_WIFI_UNCONFIRMED, problem { control.switchGuestWifi(true) })
        assertEquals("turned off again", false, router.guest!!["Enable"])
        router.guest = router.guest!! + ("SecMode" to "11i")
        router.fault = "ignored"
        assertEquals(Text.GUEST_WIFI_UNCONFIRMED, problem { control.switchGuestWifi(true) })
        router.fault = "no answer"
        control.switchGuestWifi(true) // it did, only the answer was lost
        assertEquals(true, router.guest!!["Enable"])
        router.guest = null
        assertEquals(Text.GUEST_WIFI_NONE, problem { control.guestWifi() })
        assertEquals(Text.GUEST_WIFI_NONE, problem { control.switchGuestWifi(true) })
    }

    // --- the DNS -------------------------------------------------------------------------------

    @Test fun `a protective DNS and back`() {
        val before = router.lan
        assertNull(control.homeDns().choice)
        control.setHomeDns(Protective.CLOUDFLARE)
        assertEquals(before + mapOf("DNSServerone" to "1.1.1.3", "DNSServertwo" to "1.0.0.3"), router.lan)
        control.setHomeDns(Protective.ADGUARD)
        assertEquals(Protective.ADGUARD, control.homeDns().choice)
        control.setHomeDns(null)
        assertEquals("not what was before AdGuard, but what the user had", before, router.lan)
        control.setHomeDns(null)
        assertEquals(3, router.count(LAN))
        assertEquals("the line is not touched", 0, router.calls.count { it.method == "POST" && it.path == FakeRouter.WAN })
    }

    @Test fun `the router chooses when nothing is known`() {
        router.lan = router.lan + mapOf("DNSServerone" to "1.1.1.3", "DNSServertwo" to "1.0.0.3") // set by the computer
        control.setHomeDns(null)
        assertTrue(control.homeDns().automatic)
        control.setHomeDns(Protective.OPENDNS)
        assertEquals("false", router.lan["dnsmode"])
        control.setHomeDns(null)
        assertTrue(control.homeDns().automatic)
    }

    @Test fun `a silent server is never chosen`() {
        dnsAnswers = false
        assertEquals(Text.DNS_SILENT, problem { control.setHomeDns(Protective.CLOUDFLARE) })
        assertEquals(listOf("1.1.1.3", "1.0.0.3"), asked)
        assertTrue(router.calls.isEmpty())
    }

    @Test fun `a DNS that goes wrong`() {
        val before = router.lan
        for (fault in listOf("breaks", "ignored")) {
            router.fault = fault
            assertEquals(Text.DNS_UNCONFIRMED, problem { control.setHomeDns(Protective.CLOUDFLARE) })
            assertEquals(fault, before, router.lan)
        }
        router.fault = "no answer"
        control.setHomeDns(Protective.CLOUDFLARE)
        assertEquals(Protective.CLOUDFLARE, control.homeDns().choice)
        router.lan = router.lan + ("ServerEnable" to false)
        assertEquals(Text.DNS_UNUSED, problem { control.setHomeDns(Protective.ADGUARD) })
    }

    @Test fun `a damaged note counts as unknown`() {
        for (damage in listOf("{", "", "5", "[\"1.1.1.1\"]")) assertNull(damage, readServers(damage))
        assertEquals(emptyList<String>(), readServers("[]"))
        assertEquals(listOf("192.168.1.1", "8.8.8.8"), readServers(toJson(listOf("192.168.1.1", "8.8.8.8"))))
    }

    @Test fun `asking a server`() {
        for ((flags, count, good) in listOf(Triple(0x80, 1, true), Triple(0x83, 0, false), Triple(0x83, 1, false), Triple(0x80, 0, false), Triple(-1, 0, false))) {
            DatagramSocket(0, InetAddress.getByName("127.0.0.1")).use { server ->
                val helper = thread {
                    val question = DatagramPacket(ByteArray(512), 512).also(server::receive)
                    val reply = question.data.copyOf(question.length)
                    reply[2] = 0x81.toByte()
                    reply[3] = flags.toByte()
                    reply[7] = count.toByte()
                    if (flags >= 0) server.send(DatagramPacket(reply, reply.size, question.socketAddress))
                }
                assertEquals("$flags $count", good, answers("127.0.0.1", ::DatagramSocket, server.localPort, 300))
                helper.join()
            }
        }
    }
}
