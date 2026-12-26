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

    @Test fun `counters begin again and routers are restarted`() {
        fun between(old: Moved, new: Moved, seconds: Long = 10) = flow(Count(0, mapOf(AIR to old)), Count(seconds, mapOf(AIR to new)), AIR)
        assertEquals(Flow(5000, 50, 10, true), between(Moved((1L shl 32) - 1000, 10, 5000, 10), Moved(4000, 60, 5005, 11)))
        assertEquals("after a restart", Flow(700, 60, 10, false), between(Moved(5000, 10, 5000, 10), Moved(700, 60, 7, 1)))
        val many = between(Moved(5000, 10, 5000, 10), Moved(6000, 10, 5000 + (1L shl 32) / 1000, 10), 18_000)
        assertEquals("it may have turned once unseen", Flow(1000, 0, 18_000, false), many)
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
        val now = home.copy(usage = control.measure(home))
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
        assertEquals(true, home.usage!!.devices[PC]!!.busy)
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
        val text = usage.copy(seen = mapOf(TV to Seen(5), PC to Seen(7, 6))).toText("one")
        assertEquals(usage.counts to mapOf(TV to Seen(5), PC to Seen(7, 6)), Usage.of(text, "one")!!.run { counts to seen })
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
