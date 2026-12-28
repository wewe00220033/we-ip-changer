package weip

import java.net.HttpURLConnection
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import weip.FakeRouter.Companion.KID
import weip.FakeRouter.Companion.KID_CABLE
import weip.FakeRouter.Companion.PC
import weip.FakeRouter.Companion.PHONE
import weip.FakeRouter.Companion.TV

private const val MB = 1_000_000L

/** What follows from the router's counters, and what must not be claimed. */
class UsageTest {
    private val router = FakeRouter()
    private val pace = FakePace()
    private val books = FakeBooks()
    private var own: Moved? = null
    private val control = Control(
        Sessions(FakeLogins(Login(router.host, FakeRouter.USER, FakeRouter.PASSWORD, null)), { it.openConnection() as HttpURLConnection }),
        books, FakeRouter.PHONE_IP, pace, ownTraffic = { own },
    )

    @After fun close() {
        assertNull("logged out", router.session)
        router.close()
    }

    private fun device(key: String, port: String = "SSID1", active: Boolean = true) = Device(key, active = active, port = port)

    /** Two counts, ten seconds apart, with these bytes to the devices in between. */
    private fun states(ways: Map<String, Long>, devices: List<Device>, moved: Long? = null, before: Long = 0): Map<String, Boolean?> {
        val old = Count(1000, ways.mapValues { Moved(0, 0) }, moved?.let { Moved(before, 0) })
        val new = Count(1010, ways.mapValues { (_, down) -> Moved(down, 0, down / 1000) }, moved?.let { Moved(it, 0) })
        return judge(old, new, devices, setOf(PHONE)).mapValues { it.value.busy }
    }

    private val two = listOf(device(PHONE), device(TV))

    @Test fun `everybody on a quiet way is quiet and the only one on a busy way is busy`() {
        val there = listOf(device(PHONE), device(TV), device(PC, "LAN1"), device(KID_CABLE, "lan4"), device(KID, "LAN4", active = false))
        val found = states(mapOf(AIR to 9 * MB, "LAN1" to 5 * MB, "LAN4" to 20_000L), there)
        assertEquals(mapOf(PHONE to null, TV to null, PC to true, KID_CABLE to false), found)
    }

    @Test fun `what this phone moved is taken off`() {
        assertEquals(mapOf(PHONE to false, TV to true), states(mapOf(AIR to 5 * MB), two, 1000))
        assertEquals(mapOf(PHONE to false, TV to false), states(mapOf(AIR to 50_000L), two, 20_000))
        // Both count a little differently, so a small rest beside a lot of its own says nothing.
        assertEquals(mapOf(PHONE to true), states(mapOf(AIR to 10 * MB), two, 9 * MB))
        assertEquals(mapOf(PHONE to true), states(mapOf(AIR to 9 * MB), two, 9 * MB))
        assertEquals(mapOf(PHONE to true, TV to true), states(mapOf(AIR to 20 * MB), two, 9 * MB))
        val three = states(mapOf(AIR to 5 * MB), two + device(PC), 1000)
        assertEquals(mapOf(PHONE to false, TV to null, PC to null), three)
    }

    @Test fun `numbers of this phone that cannot be true make it one of the devices`() {
        val nobody = mapOf(PHONE to null, TV to null)
        assertEquals(nobody, states(mapOf(AIR to 5 * MB), two))
        assertEquals(nobody, states(mapOf(AIR to 5 * MB), two, 5, before = 900))
        assertEquals(nobody, states(mapOf(AIR to 5 * MB), two, 90 * MB))
        // The phone was restarted, and has sent more since than it had before.
        val (old, new) = Count(0, mapOf(AIR to Moved(0, 0)), Moved(900, 0)) to Count(10, mapOf(AIR to Moved(5 * MB, 0)), Moved(5, 5000))
        assertEquals(nobody, judge(old, new, two, setOf(PHONE)).mapValues { it.value.busy })
    }

    private fun one(speed: Double) = states(mapOf(AIR to (speed * 10).toLong()), listOf(device(TV)))[TV]

    @Test fun `light use counts, and more devices together say more`() {
        assertEquals(listOf(false, true), listOf(busyFrom(1) - 1, busyFrom(1)).map(::one))
        assertEquals("it took 8000 bytes in a second before", true, one(5000.0))
        val four = listOf(PC, TV, KID, KID_CABLE).map { device(it, "LAN4") }
        for ((speed, busy) in listOf(4900L to false, 5100L to null)) {
            assertEquals("$speed", setOf(busy), states(mapOf("LAN4" to speed * 10), four).values.toSet())
        }
        assertEquals(mapOf(PC to null, TV to null), states(mapOf(AIR to 60_000L), listOf(device(PC), device(TV))))
    }

    /** Measured on a real HG630 V2 at night: bytes in a second on a cable with four idle devices, and
     * on the Wi-Fi with one computer (its own count, the router's count, packets) and one phone. */
    @Test fun `a real evening without use gives no alarm`() {
        val four = listOf(PC, TV, KID, KID_CABLE).map { device(it, "LAN4") }
        for (speed in listOf(176L, 182, 1371, 1283, 721, 521, 182, 171, 720, 912, 593, 1060, 2981, 418, 853)) {
            assertEquals("$speed", setOf(false), states(mapOf("LAN4" to speed * 10), four).values.toSet())
        }
        val beside = listOf(
            listOf(66864L, 77068, 198), listOf(85444L, 100652, 235), listOf(141550L, 161017, 367), listOf(92878L, 107888, 249),
            listOf(62012L, 71977, 204), listOf(70919L, 84010, 229), listOf(122958L, 134579, 237), listOf(109683L, 123926, 216),
            listOf(169689L, 181686, 337), listOf(116869L, 138953, 260), listOf(102302L, 118664, 246), listOf(148707L, 162003, 270),
            listOf(81894L, 91255, 185), listOf(40913L, 49133, 144), listOf(42798L, 51983, 145),
        )
        for ((mine, total, packets) in beside) assertTrue("$mine", judged(mine, total, packets)[TV] != true)
        // The router counts about 60 bytes more for each packet, and not a share of everything. So a
        // small video on one device is seen while this phone downloads.
        assertEquals(mapOf(PHONE to true, TV to true), judged(2_500_000, 2_500_000 + 2000 * 60 + 250_000, 2000))
    }

    private fun judged(mine: Long, total: Long, packets: Long) = judge(
        Count(0, mapOf(AIR to Moved(0, 0)), Moved(0, 0)), Count(10, mapOf(AIR to Moved(total * 10, 0, packets * 10)), Moved(mine * 10, 0)), two, setOf(PHONE),
    ).mapValues { it.value.busy }

    @Test fun `counters begin again and routers are restarted`() {
        fun between(old: Moved, new: Moved, seconds: Long = 10) = flow(Count(0, mapOf(AIR to old)), Count(seconds, mapOf(AIR to new)), AIR)
        assertEquals(Flow(5000, 50, 10, true, 6), between(Moved((1L shl 32) - 1000, 10, 5000, 10), Moved(4000, 60, 5005, 11)))
        assertEquals("after a restart", Flow(700, 60, 10, false, 8), between(Moved(5000, 10, 5000, 10), Moved(700, 60, 7, 1)))
        val many = between(Moved(5000, 10, 5000, 10), Moved(6000, 10, 5000 + (1L shl 32) / 1000, 10), 18_000)
        assertEquals("it may have turned once unseen", Flow(1000, 0, 18_000, false, (1L shl 32) / 1000), many)
        assertNull(between(Moved(1, 1), Moved(2, 2), 0))
        assertNull(flow(Count(0, emptyMap()), Count(9, mapOf(AIR to Moved(1, 1))), AIR))
    }

    private fun later(seconds: Long, vararg moved: Pair<String, Long>) {
        for ((way, down) in moved) router.move(way, down)
        pace.start = pace.start.plusSeconds(seconds)
    }

    @Test fun `the second count says who is busy and only reads`() {
        val home = control.look()
        assertNull(home.usage!!.now)
        assertTrue(home.usage!!.devices.isEmpty())
        later(10, "LAN1" to 3 * MB)
        val asked = router.calls.size
        val now = control.measure(home)
        assertEquals(mapOf(PHONE to false, TV to false, PC to true, KID_CABLE to false), now.usage!!.devices.mapValues { it.value.busy })
        assertEquals(300_000.0, now.traffic(now.row(PC)!!)!!.speed, 1.0)
        val read = router.calls.drop(asked).filter { it.method == "GET" }.map { it.path }
        assertEquals(listOf(FakeRouter.PORTS, FakeRouter.AIR_COUNTS), read.takeLast(2))
        assertEquals(setOf(FakeRouter.LOGIN, FakeRouter.LOGOUT), router.calls.filter { it.method == "POST" }.map { it.path }.toSet())
    }

    @Test fun `a device that is cut is not called busy`() {
        control.cut(listOf(PC), null)
        later(10, "LAN1" to 3 * MB)
        val home = control.look()
        assertNull("somebody else, or nobody", home.usage!!.devices[PC])
        assertNull(home.traffic(home.row(PC)!!))
    }

    @Test fun `a cut counts only once`() {
        assertTrue(control.cut(listOf(TV), null).usage != null)
        assertEquals(1, router.calls.count { it.path == FakeRouter.PORTS })
    }

    @Test fun `when somebody was last there`() {
        val start = control.look().usage!!.last.at
        later(10, "LAN1" to 3 * MB)
        router.hosts.first { it.mac == TV }.active = false
        control.look()
        later(7200)
        val seen = control.look().usage!!.seen
        assertEquals(Seen(start + 7210, start + 10), seen[PC])
        assertEquals(Seen(start), seen[TV])
        assertNull(seen[KID])
    }

    // --- what was wrongly called quiet ---------------------------------------------------------

    @Test fun `an access point and a cut device do not hide the only one that is left`() {
        val there = listOf(device(PC, "LAN4"), device(TV, "LAN4"), device(KID, "LAN4"))
        val (old, new) = Count(0, mapOf("LAN4" to Moved(0, 0))) to Count(10, mapOf("LAN4" to Moved(5 * MB, 0)))
        fun found(cut: Set<String> = emptySet(), hubs: Set<String> = emptySet()) = judge(old, new, there, emptySet(), cut, hubs).mapValues { it.value.busy }
        assertEquals(mapOf(PC to null, TV to null, KID to null), found())
        assertEquals(mapOf(TV to null, KID to null), found(hubs = setOf(PC)))
        assertEquals(mapOf(TV to true), found(setOf(KID), setOf(PC)))
        assertEquals("nobody else is listed", mapOf(PC to true), found(setOf(KID, TV), setOf(PC)))
        assertEquals(emptyMap<String, Boolean?>(), found(setOf(KID, TV, PC)))
    }

    @Test fun `a video that comes in portions`() {
        control.look()
        var home = control.look()
        for (portion in listOf(4 * MB, 0, 0, 0, 0)) {
            later(10, "LAN1" to portion)
            home = control.look()
            assertEquals(true, home.usage!!.devices[PC]!!.busy)
        }
        for (n in 1..4) {
            later(10)
            home = control.look()
        }
        assertEquals("quiet for longer than a minute", false, home.usage!!.devices[PC]!!.busy)
    }

    @Test fun `somebody who has left may have been the one`() {
        router.hosts.first { it.mac == KID_CABLE }.port = "LAN1"
        control.look()
        later(10, "LAN1" to 4 * MB)
        assertNull(control.look().usage!!.devices[PC]!!.busy)
        router.hosts.first { it.mac == KID_CABLE }.active = false
        later(10)
        assertEquals(false, control.look().usage!!.devices[PC]!!.busy)
    }

    @Test fun `movement that may be of several devices is remembered`() {
        router.hosts.first { it.mac == KID_CABLE }.port = "LAN1"
        control.look()
        later(10, "LAN1" to 4 * MB)
        val home = control.look()
        val row = home.row(PC)!!
        assertEquals(400_000.0, home.shared(row)!!, 1.0)
        assertEquals(Hint.AMONG, home.glance(row).first().hint)
        later(300)
        val then = control.look()
        assertNull(then.shared(then.row(PC)!!))
        assertEquals(Glance(Hint.MAYBE, 300.0), then.glance(then.row(PC)!!).first())
        books.edit { it.markHub(listOf(KID_CABLE), true) }
        later(10, "LAN1" to 4 * MB)
        val marked = control.look()
        assertEquals(true to true, marked.usage!!.devices[PC]!!.busy to marked.row(KID_CABLE)!!.hub)
        assertEquals("only what is certain now", listOf(Hint.BUSY), marked.glance(marked.row(PC)!!).map { it.hint }.filter { it < Hint.ON })
        assertEquals(books.book, Book.of(books.book.toText()))
        assertTrue(books.book.forget(listOf(KID_CABLE)).hubs.isEmpty())
    }

    @Test fun `the last minutes and the last hours`() {
        control.look()
        later(4 * 3600, "WIFI" to 900 * MB)
        control.look()
        later(400, "WIFI" to 70 * MB)
        val found = control.look().usage!!
        assertNull("too long ago to say something about now", found.now)
        assertEquals(listOf(70 * MB to 400L, 970 * MB to 14_800L), listOf(LAST_MINUTES, LAST_HOURS).map { found.flow(AIR, found.since(it))!!.run { down to seconds } })
        later(25 * 3600)
        assertEquals("yesterday is over", 1, control.look().usage!!.counts.size)
    }

    @Test fun `what is kept stays small, and damage is only a new beginning`() {
        var usage: Usage? = null
        for (n in 0L until 2000) usage = usage.plus(Count(n * 30, mapOf(AIR to Moved(n, n, n, n))), emptyList(), emptySet())
        assertTrue("${usage!!.counts.size}", usage.counts.size in 100..400)
        val seen = mapOf(TV to Seen(5), PC to Seen(7, 6), KID to Seen(9, null, 8), PHONE to Seen(9, 7, 8))
        val text = usage.copy(seen = seen).toText("one")
        assertEquals(usage.counts to seen, Usage.of(text, "one")!!.run { counts to this.seen })
        val before = """{"router":"one","counts":[{"at":1,"ways":{},"own":[]}],"seen":{"$TV":[5],"$PC":[7,6]}}"""
        assertEquals("as 0.11.0 wrote it", mapOf(TV to Seen(5), PC to Seen(7, 6)), Usage.of(before, "one")!!.seen)
        assertNull(Usage.of(text, "other"))
        val old = Usage(listOf(Count(1, mapOf(AIR to Moved(1, 2, 3, 4)), Moved(5, 6)))).toText("one")
        assertEquals(Moved(5, 6), Usage.of(old, "one")!!.last.own!!.copy(packetsDown = 0, packetsUp = 0))
        for (damage in listOf(null, "", "[]", "{}", old.dropLast(3), """{"router":"one","counts":[],"seen":{}}""", old.replace("[1,2,3,4]", "[1]"))) {
            assertNull("$damage", Usage.of(damage, "one"))
        }
        assertEquals("a clock that was set back", 1, usage.plus(Count(100, emptyMap()), emptyList(), emptySet()).counts.count { it.at >= 100 })
    }

    @Test fun `the list works without counters`() {
        router.counts = false
        val home = control.look()
        assertEquals(5, home.rows.size)
        assertNull(home.usage)
        assertNull(books.traffic)
        assertEquals("not worth another login", 1, router.count(FakeRouter.LOGIN))
    }

    @Test fun `the signal is that of the router`() {
        router.hosts[1] = FakeRouter.Host(TV, "tv", "192.168.1.9", signal = -41)
        val home = control.look()
        assertEquals(listOf(-41, null), listOf(TV, PC).map { home.row(it)!!.device.signal })
    }
}
