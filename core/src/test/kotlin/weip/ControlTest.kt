package weip

import java.net.HttpURLConnection
import java.time.Duration
import java.time.LocalDateTime
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import weip.FakeRouter.Companion.KID
import weip.FakeRouter.Companion.KID_CABLE
import weip.FakeRouter.Companion.PC
import weip.FakeRouter.Companion.PHONE
import weip.FakeRouter.Companion.STRANGER
import weip.FakeRouter.Companion.TV

class ControlTest {
    private val router = FakeRouter()
    private val pace = FakePace()
    private val books = FakeBooks()
    private val said = mutableListOf<Text>()
    private val hour = Duration.ofHours(1)

    private fun control(own: String? = FakeRouter.PHONE_IP) = Control(
        Sessions(
            FakeLogins(Login(router.host, FakeRouter.USER, FakeRouter.PASSWORD, null)),
            { it.openConnection() as HttpURLConnection }, say = { said += it.text },
        ),
        books, own, pace,
    )

    private val control = control()

    @Before fun follow() { router.clock = { pace.clock() } }

    @After fun close() {
        assertNull("logged out", router.session)
        router.close()
    }

    private fun problem(action: () -> Unit) = assertThrows(AppError::class.java) { action() }.problem.text

    private fun changes() = listOf("create", "update", "delete").sumOf { router.count(FakeRouter.RULES, it) } + router.count(FakeRouter.WIFI)

    private fun later(time: Duration) { pace.start = pace.start.plus(time) }

    private fun oneCard() { books.book = Book(names = mapOf(KID to "Kid", KID_CABLE to "Kid")) }

    // --- the times of a rule -------------------------------------------------------------

    /** Checked minute by minute against the pretend router, which follows the rule as it is written. */
    private fun follows(use: Use, now: LocalDateTime, length: Duration) {
        val end = endOf(now, length)
        assertFalse(end.isBefore(now.plus(length)) && length <= Duration.ofDays(5))
        router.rules.clear()
        router.clock = { now }
        val control = Control(
            Sessions(FakeLogins(Login(router.host, FakeRouter.USER, FakeRouter.PASSWORD, null)), { it.openConnection() as HttpURLConnection }),
            FakeBooks(), FakeRouter.PHONE_IP, pace,
        )
        if (use == Use.GUEST) control.welcome(listOf(TV), length) else control.cut(listOf(TV), length)
        var time = now
        while (time.isBefore(now.plusDays(6))) {
            val quiet = time.hour == 4 && time.minute == 0 // the minute that the router always allows
            val online = time.isBefore(end) == (use == Use.GUEST)
            val last = time.hour == 23 && time.minute == 59 // no rule can say anything about it
            if (!quiet && !last) {
                assertEquals("$use $now +$length at $time", online, router.allows(TV, time))
            }
            time = time.plusMinutes(1)
        }
    }

    private val moments = listOf("2026-03-02T20:00:00", "2026-03-01T23:58:30", "2026-12-31T23:30:00", "2026-03-04T00:00:00")
    private val lengths = listOf(Duration.ofMinutes(5), Duration.ofHours(2), Duration.ofHours(30), Duration.ofDays(5))

    @Test fun `a cut is offline exactly for the time`() {
        for (now in moments) for (length in lengths) follows(Use.DEVICE, LocalDateTime.parse(now), length)
    }

    @Test fun `a guest is online exactly for the time`() {
        for (now in moments) for (length in lengths) follows(Use.GUEST, LocalDateTime.parse(now), length)
    }

    @Test fun `names of rules are those of the Windows program`() {
        val end = LocalDateTime.of(2026, 3, 2, 21, 5)
        assertEquals("weip-dev-202603022105", cutRule(Use.DEVICE, listOf(TV), pace.clock(), end).name)
        assertEquals("weip-home-open", cutRule(Use.HOME, listOf(TV), pace.clock(), null).name)
        val read = Rule("1", "weip-guest-202603022105", listOf(TV), emptyList())
        assertEquals(Use.GUEST to end, read.use to read.until)
        for (other in listOf("homework", "weip-dev-", "weip-dev-1", "weip-x-open", "x weip-dev-open")) {
            assertNull(other, Rule("1", other, emptyList(), emptyList()).use)
        }
    }

    @Test fun `addresses are read in every spelling`() {
        for (one in listOf("00:00:5e:00:53:01", "00-00-5E-00-53-01", " 00005e005301 ", "0000.5e00.5301")) assertEquals(PC, macKey(one))
        for (sign in "\u200B\u200E\u200F\u202A\u202B\u202C\u202D\u202E\u2066\u2067\u2068\u2069\uFEFF") {
            assertEquals("U+${sign.code.toString(16)}", PC, macKey("${sign}00:00$sign:5e:00:53:01$sign"))
        }
        for (bad in listOf(null, "", "00:00:5E:00:53", "00:00:5E:00:53:0G", "192.168.1.1")) assertEquals("", macKey(bad))
        assertTrue(oneDevice(PC))
        for (group in listOf("", "FF:FF:FF:FF:FF:FF", "01:00:5E:00:53:01", "00:00:00:00:00:00")) assertFalse(oneDevice(group))
    }

    // --- the list ------------------------------------------------------------------------

    @Test fun `this phone is the first and known by the address it has now`() {
        books.book = Book(names = mapOf(PHONE to "Zed", KID_CABLE to "Zed", TV to "Aunt"))
        val home = control.look()
        assertEquals(PHONE to FakeRouter.PHONE_IP, home.own!!.device.key to home.here)
        assertEquals("also with another device of the same person", listOf(PHONE, KID_CABLE), home.people.first().map { it.device.key })
        assertEquals(FakeRouter.PHONE_IP, control.measure(home).here)
        router.hosts[0].active = false
        control.look().run { assertEquals(null to FakeRouter.PHONE_IP, own to here) }
        for (unknown in listOf(null, "")) control(unknown).look().run { assertEquals(null to null, own to here) }
    }

    @Test fun `the list says who is who`() {
        val home = control.look()
        assertEquals(listOf(PHONE), home.rows.filter { it.mine }.map { it.device.key })
        assertEquals(PHONE, home.rows.first().device.key)
        assertEquals(KID, home.rows.last().device.key) // the one that is away
        assertTrue(home.row(KID)!!.device.madeUpMac)
        assertEquals("Kid-Phone-Ethernet", home.row(KID)!!.looksLike)
        assertTrue(home.rows.none { it.new })
        assertEquals(0, changes())
        router.hosts += FakeRouter.Host(STRANGER, "x", "192.168.1.50")
        assertEquals(listOf(STRANGER), control.look().rows.filter { it.new }.map { it.device.key })
    }

    @Test fun `a new device stays marked until the user has seen it`() {
        assertEquals("the first list is where it starts", emptyList<String>(), control.look().strangers)
        router.hosts += FakeRouter.Host(STRANGER, "x", "192.168.1.50")
        assertEquals(listOf("x"), control.look().strangers)
        router.hosts += FakeRouter.Host("00:00:5E:00:53:78", "y", "192.168.1.51")
        assertEquals(listOf("x", "y"), control.look().strangers)
        books.edit { it.rename(listOf(STRANGER), "Aunt") }
        assertEquals(listOf("y"), control.look().strangers)
        books.edit { it.greet() }
        assertTrue(control.look().strangers.isEmpty())
        assertEquals("nothing is done about it", 0, changes())
        books.edit { it.rename(listOf("00:00:5E:00:53:79"), "Added by hand") }
        router.hosts += FakeRouter.Host("00:00:5E:00:53:79", "z", "192.168.1.52")
        assertTrue(control.look().strangers.isEmpty())
    }

    @Test fun `copied text may have signs that nobody sees`() {
        val home = control.look()
        assertEquals(PC, home.find("\u2068192.168.1.7\u2069"))
        assertEquals(PC, home.find("\u200E$PC\u200F"))
        books.edit { it.rename(listOf(KID), "\u2067Kid\u2069") }
        assertEquals("or the same name would make a second person", mapOf(KID to "Kid"), books.book.names)
        val family = "\uD83D\uDC68\u200D\uD83D\uDC67" // two people that a joiner makes one
        books.edit { it.rename(listOf(TV), family) }
        assertEquals(family, books.book.names[TV])
        books.edit { it.rename(listOf(TV), "\u200F ") }
        assertNull("nothing to see is no name", books.book.names[TV])
    }

    @Test fun `the button counts only what the list shows`() {
        control.look()
        val visitor = FakeRouter.Host(STRANGER, "x", "192.168.1.50")
        router.hosts += visitor
        assertEquals(listOf("x"), control.look().strangers)
        router.hosts -= visitor // the router forgets those that stay away
        assertTrue(control.look().strangers.isEmpty())
        assertTrue(books.book.fresh.isEmpty())
        router.hosts += visitor
        assertEquals("nobody has seen it yet", listOf("x"), control.look().strangers)
        books.edit { it.greet() }
        router.hosts -= visitor
        control.look()
        router.hosts += visitor
        assertTrue("known from now on", control.look().strangers.isEmpty())
    }

    @Test fun `this phone is never a stranger`() {
        control.look()
        router.hosts += FakeRouter.Host(STRANGER, "my-phone", "192.168.1.50") // with an address made up again
        val home = control(own = "192.168.1.50").look()
        assertTrue(home.row(STRANGER)!!.mine)
        assertTrue(home.strangers.isEmpty())
        assertTrue(books.book.fresh.isEmpty())
        assertTrue("it has been here before", control.look().strangers.isEmpty())
    }

    @Test fun `a phone that changed its address is new with a hint`() {
        books.edit { it.rename(listOf(KID), "Kid") }
        assertTrue("alike, but not new", control.look().run { row(KID)!!.looksLike != null && perhapsKnown.isEmpty() })
        router.hosts += FakeRouter.Host(STRANGER, "Kid-Phone-Wireless", "192.168.1.50")
        val home = control.look()
        assertEquals(listOf("Kid-Phone-Wireless"), home.strangers)
        assertEquals(listOf("Kid-Phone-Wireless" to "Kid"), home.perhapsKnown)
        assertEquals("only told", 0, changes())
        books.edit { home.link(it, STRANGER, KID) }
        assertTrue(control.look().run { strangers.isEmpty() && perhapsKnown.isEmpty() })
    }

    @Test fun `two new ones are no hint for each other`() {
        control.look()
        router.hosts += FakeRouter.Host(STRANGER, "Guest-Wireless", "192.168.1.50")
        router.hosts += FakeRouter.Host("00:00:5E:00:53:78", "Guest-Ethernet", "192.168.1.51", active = false)
        val home = control.look()
        assertEquals(2, home.strangers.size)
        assertEquals("Guest-Ethernet", home.row(STRANGER)!!.looksLike)
        assertTrue(home.perhapsKnown.isEmpty())
    }

    @Test fun `this phone knows that it was cut on purpose`() {
        assertFalse(control.isCut())
        control.cut(listOf(TV), hour)
        assertFalse(control.isCut())
        control.cutAll(hour)
        assertTrue(control.isCut())
        assertFalse(control(own = null).isCut())
        later(hour)
        val before = changes()
        assertFalse(control.isCut())
        assertEquals("only reads", before, changes())
        control.look()
    }

    @Test fun `an address that somebody else had before is not mine`() {
        router.hosts += FakeRouter.Host(STRANGER, "old", FakeRouter.PHONE_IP, active = false)
        assertEquals(listOf(PHONE), control.look().rows.filter { it.mine }.map { it.device.key })
        assertTrue(control(own = null).look().rows.none { it.mine })
    }

    @Test fun `one person has one name, cut and protection`() {
        var home = control.look()
        books.edit { home.link(it, KID, KID_CABLE) }
        home = home.with(books.book)
        assertEquals(setOf(KID, KID_CABLE), home.people.single { it.size == 2 }.map { it.device.key }.toSet())
        assertNull(home.row(KID)!!.looksLike)
        books.edit { it.protect(listOf(KID), true) }
        home = home.with(books.book)
        assertTrue(home.row(KID_CABLE)!!.guarded)
        assertFalse(home.row(KID_CABLE)!!.guardedItself)
        assertEquals(Text.DEVICE_GUARDED, problem { control.cut(listOf(KID_CABLE), hour) })
        assertEquals(0, changes())
    }

    @Test fun `a linked name is never the name of somebody else`() {
        books.book = Book(names = mapOf(TV to "Kid"))
        val home = control.look()
        val book = home.link(books.book.rename(listOf(KID), "kid"), KID, KID_CABLE)
        assertEquals("kid 2", book.names[KID])
        assertEquals("kid 2", book.names[KID_CABLE])
        assertEquals("Kid", book.names[TV])
    }

    @Test fun `a device is found by its MAC or its IP`() {
        router.hosts += FakeRouter.Host(STRANGER, "old", "192.168.1.9", active = false)
        val home = control.look()
        assertEquals(TV, home.find(" 192.168.1.9 "))
        assertEquals("00:00:5E:00:53:20", home.find("00-00-5e-00-53-20"))
        assertEquals(Text.IP_UNKNOWN, problem { home.find("192.168.1.200") })
        for (bad in listOf("", "tv", "FF:FF:FF:FF:FF:FF")) assertEquals(bad, Text.MAC_WRONG, problem { home.find(bad) })
    }

    @Test fun `a device added by hand is cut before it ever joins`() {
        books.edit { it.rename(listOf(STRANGER), "  New   phone ") }
        val row = control.look().row(STRANGER)!!
        assertEquals("New phone", row.name)
        assertNotNull(control.cut(listOf(STRANGER), null).row(STRANGER)!!.cut)
        assertFalse(router.allows(STRANGER, pace.clock().plusDays(3)))
    }

    @Test fun `a removed device comes back as a new one`() {
        control.look()
        books.edit { it.rename(listOf(KID), "Kid").protect(listOf(KID), true) }
        books.edit { it.forget(listOf(KID)) }
        assertNull(control.look().row(KID))
        router.hosts.first { it.mac == KID }.active = true
        val row = control.look().row(KID)!!
        assertEquals("Kid-Phone-Wireless" to false, row.name to row.guarded)
        assertTrue(row.new)
    }

    @Test fun `the book survives being written, and damage is told`() {
        val book = Book(mapOf(PC to "كمبيوتر \"1\""), setOf(PC), setOf(PC, TV), setOf(KID), setOf(TV))
        assertEquals(book, Book.of(book.toText()))
        val older = book.toText().replace(Regex(",\"fresh\":\\[[^\\]]*\\]"), "")
        assertFalse("fresh" in older)
        assertEquals("written before 0.4.0", book.copy(fresh = emptySet()), Book.of(older))
        for (bad in listOf("", "{}", "[]", book.toText().dropLast(5))) assertEquals(bad, Text.BOOK_DAMAGED, problem { Book.of(bad) })
    }

    // --- cutting ---------------------------------------------------------------------------

    @Test fun `a timed cut ends by itself and its rule is deleted`() {
        val home = control.cut(listOf(TV), hour)
        assertEquals(LocalDateTime.of(2026, 3, 2, 21, 0), home.end(home.row(TV)!!.cut!!))
        assertEquals(setOf(TV), router.offline())
        later(hour)
        assertEquals(emptySet<String>(), router.offline()) // before this phone does anything
        assertNull(control.look().row(TV)!!.cut)
        assertTrue(router.rules.isEmpty())
    }

    @Test fun `a cut for a month ends on time once somebody has looked in its last days`() {
        control.setDaily(listOf(PC), Daily(22 * 60, 6 * 60))
        for (key in listOf(TV, PC)) control.cut(listOf(key), LONGEST)
        val end = pace.clock().plusDays(30)
        val home = control.look()
        assertEquals(end, home.end(home.row(TV)!!.cut!!))
        val far = home.row(TV)!!.cut!!.far!!
        assertEquals(end.toLocalDate().minusDays(6).atStartOfDay(), far)
        val before = changes()
        later(Duration.ofDays(20))
        control.look()
        assertEquals("nothing to do yet", before, changes())
        for (day in 0L..9) assertEquals("$day", setOf(TV, PC), router.offline(pace.clock().plusDays(day)))
        pace.start = far.plusHours(5)
        val names = router.rules.map { it["RuleName"] }.toSet()
        val now = control.look()
        assertEquals("the same rules with other hours", names, router.rules.map { it["RuleName"] }.toSet())
        assertNull(now.row(TV)!!.cut!!.far)
        var time = pace.clock()
        while (time.isBefore(end.plusHours(1))) { // the router alone from now on
            if (time.hour != 4) assertEquals("$time", time.isBefore(end), TV in router.offline(time))
            time = time.plusMinutes(15)
        }
        later(Duration.between(pace.clock(), end.plusMinutes(1)))
        assertNull(control.look().row(TV)!!.cut)
        assertEquals("the hours of every day go on", listOf("weip-daily-2200-0600-1111111"), router.rules.map { it["RuleName"] })
    }

    @Test fun `a cut without an end and one of six days are not long ones`() {
        for (length in listOf(null, MAX_CUT, Duration.ofDays(5))) {
            assertNull("$length", control.cut(listOf(TV), length).row(TV)!!.cut!!.far)
        }
        assertNotNull(control.cut(listOf(TV), MAX_CUT.plusDays(1)).row(TV)!!.cut!!.far)
        assertNull("hours of every day", Rule("1", "weip-daily-2200-0600-1111111", listOf(TV), List(7) { NEVER }).far)
    }

    @Test fun `the hours of a long cut are known when the router's clock is right`() {
        val end = LocalDateTime.of(2027, 3, 20, 18, 0)
        val rule = cutRule(Use.DEVICE, listOf(PC), end.minusDays(20), end, Daily(22 * 60, 6 * 60)).copy(id = "7")
        val near = end.minusDays(2)
        assertNull(rule.closer(Clock(near, "Unsynchronized")))
        assertNull(rule.closer(Clock(end.minusDays(9), "Synchronized")))
        val closer = rule.closer(Clock(near, "Synchronized"))!!
        assertEquals(listOf("7", rule.name, rule.daily, null), listOf(closer.id, closer.name, closer.daily, closer.far))
        assertNotNull(closer.daily)
        assertNull("once is enough", closer.closer(Clock(near, "Synchronized")))
    }

    // --- the list that stays open ------------------------------------------------------------

    private fun read(action: () -> Unit): List<String> {
        val before = router.calls.size
        action()
        return router.calls.drop(before).filter { it.method == "GET" }.map { it.path }
    }

    @Test fun `an open list asks only for what changes fast`() {
        router.allowed = listOf(PHONE, PC, TV)
        var home = control.look()
        later(Duration.ofSeconds(15))
        var asked = read { home = control.follow(home) }
        assertFalse(FakeRouter.WIFI in asked || FakeRouter.LOG in asked)
        assertTrue(asked.containsAll(listOf(FakeRouter.CLOCK, FakeRouter.RULES, FakeRouter.DEVICES, FakeRouter.PORTS)))
        assertTrue("what is known stays", home.hasList && home.usage?.now != null && home.presence != null)
        router.hosts.first { it.mac == TV }.active = false
        router.hosts += FakeRouter.Host(STRANGER, "x", "192.168.1.50")
        later(Duration.ofSeconds(15))
        asked = read { home = control.follow(home) }
        assertTrue("somebody left", FakeRouter.LOG in asked)
        assertEquals(false to true, home.row(TV)!!.device.active to home.row(STRANGER)!!.device.active)
        assertEquals(listOf("x"), home.strangers)
        later(Duration.ofSeconds(61))
        assertTrue("not read for a minute", FakeRouter.LOG in read { control.follow(home) })
        assertEquals("only reads", 0, changes())
    }

    @Test fun `a new name waits for a button`() {
        val home = control.look()
        books.edit { it.rename(listOf(TV), "Salon") }
        val before = router.count(FakeRouter.DEVICES, "update")
        control.follow(home)
        assertEquals("only reads", before, router.count(FakeRouter.DEVICES, "update"))
        control.look()
        assertEquals("sent", before + 1, router.count(FakeRouter.DEVICES, "update"))
    }

    @Test fun `an open list ends cuts that are over`() {
        val home = control.cut(listOf(TV), hour)
        later(hour)
        assertNull(control.follow(home).row(TV)!!.cut)
        assertTrue(router.rules.isEmpty())
    }

    @Test fun `an open list makes way`() {
        val home = control.look()
        val logins = router.count(FakeRouter.LOGIN)
        pace.cancel()
        assertThrows(Cancelled::class.java) { control.follow(home) }
        assertEquals("before it has begun", logins, router.count(FakeRouter.LOGIN))
        val other = FakePace()
        val patient = Control(
            Sessions(FakeLogins(Login(router.host, FakeRouter.USER, FakeRouter.PASSWORD, null)), { it.openConnection() as HttpURLConnection }),
            books, FakeRouter.PHONE_IP, other,
        )
        router.clock = { other.cancel(); other.clock() } // somebody presses a button in this moment
        val asked = read { assertThrows(Cancelled::class.java) { patient.follow(home) } }
        assertFalse("${asked}", FakeRouter.DEVICES in asked)
    }

    @Test fun `the router's clock may differ from the phone's`() {
        router.clock = { pace.clock().minusMinutes(47) }
        val home = control.cut(listOf(TV), hour)
        assertEquals(LocalDateTime.of(2026, 3, 2, 20, 13), home.row(TV)!!.cut!!.until)
        assertEquals(LocalDateTime.of(2026, 3, 2, 21, 0), home.end(home.row(TV)!!.cut!!))
    }

    @Test fun `without the right time there is no timed cut`() {
        router.clockStatus = "Unsynchronized"
        assertEquals(Text.ROUTER_CLOCK_WRONG, problem { control.cut(listOf(TV), hour) })
        assertEquals(0, changes())
        control.cut(listOf(TV), null)
        assertEquals(setOf(TV), router.offline())
    }

    @Test fun `a whole person or one link`() {
        oneCard()
        val home = control.look()
        control.cut(home.row(KID)!!.mates, hour)
        assertEquals(setOf(KID, KID_CABLE), router.offline())
        control.restore(listOf(KID_CABLE))
        assertEquals(setOf(KID), router.offline())
        control.restore(home.row(KID)!!.mates)
        assertTrue(router.rules.isEmpty())
    }

    @Test fun `a device never has two rules`() {
        control.cut(listOf(TV), hour)
        control.cut(listOf(PC, TV), null)
        control.welcome(listOf(TV), hour)
        val home = control.look()
        assertEquals(1, router.rules.count { TV in router.macsOf(it) })
        assertNotNull(home.row(TV)!!.guest)
        assertNull(home.row(TV)!!.cut)
        assertEquals(setOf(PC), router.offline())
    }

    @Test fun `a guest stays offline after the time, also with the phone off`() {
        control.welcome(listOf(TV), hour)
        assertEquals(emptySet<String>(), router.offline())
        later(hour)
        assertEquals(setOf(TV), router.offline())
        val row = control.look().row(TV)!!
        assertEquals("weip-dev-open", row.cut!!.name)
        assertNull(row.guest)
        assertEquals(1, router.rules.size)
        later(Duration.ofDays(6)) // the same hours of the next week
        assertEquals(setOf(TV), router.offline())
        control.restore(listOf(TV))
        assertTrue(router.rules.isEmpty())
    }

    @Test fun `a guest whose time is over needs no room for another rule`() {
        router.maxRules = 1
        control.welcome(listOf(TV), hour)
        later(hour)
        assertEquals("weip-dev-open", control.look().row(TV)!!.cut!!.name)
    }

    @Test fun `everyone else is cut, except this phone and the protected`() {
        books.edit { it.protect(listOf(PC), true) }
        control.cutOthers(hour)
        assertEquals(setOf(TV, KID, KID_CABLE), router.offline())
        router.hosts += FakeRouter.Host(STRANGER, "late", "192.168.1.50")
        assertEquals(listOf("late"), control.look().outside)
        control.restoreAll()
        assertTrue(router.rules.isEmpty())
    }

    @Test fun `everyone is cut, this phone too, and comes back on time`() {
        books.edit { it.protect(listOf(PC), true) }
        val home = control.cutAll(hour)
        assertEquals(setOf(PHONE, TV, PC, KID, KID_CABLE), router.offline())
        assertTrue(home.allCut)
        assertEquals(1, router.rules.size)
        later(hour)
        assertEquals("the router ends it by itself", emptySet<String>(), router.offline())
        assertFalse(control.look().allCut)
        assertTrue(router.rules.isEmpty())
    }

    @Test fun `from everyone to everyone else, and back`() {
        control.cutAll(null)
        var home = control.cutOthers(hour)
        assertEquals(setOf(TV, PC, KID, KID_CABLE), router.offline())
        assertTrue(home.cut != null && !home.allCut && router.rules.size == 1)
        home = control.cutAll(hour)
        assertTrue(home.allCut && router.rules.size == 1)
        assertNull(control.restoreHome().cut)
        assertEquals(emptySet<String>(), router.offline())
    }

    @Test fun `ending the cut of the home leaves a device that was cut on its own`() {
        control.cut(listOf(TV), null)
        control.cutAll(hour)
        control.restoreHome()
        assertEquals(setOf(TV), router.offline())
    }

    @Test fun `a longer cut outlasts one of everyone else`() {
        control.cut(listOf(TV), null)
        control.cutOthers(hour)
        assertEquals(setOf(TV, PC, KID, KID_CABLE), router.offline())
        later(hour)
        control.look()
        assertEquals(setOf(TV), router.offline())
    }

    @Test fun `nobody is cut when it is not clear who I am`() {
        assertEquals(Text.OWN_DEVICE_UNKNOWN, problem { control(own = "10.0.0.5").cutOthers(hour) })
        assertEquals(Text.OWN_DEVICE_UNKNOWN, problem { control(own = "10.0.0.5").cutAll(hour) })
        assertEquals(Text.DEVICE_GUARDED, problem { control.cut(listOf(PHONE), hour) })
        assertEquals(0, changes())
        control.cut(listOf(PHONE), hour, sure = true)
        assertEquals(setOf(PHONE), router.offline())
    }

    @Test fun `rules made on the router's page are never touched`() {
        router.ownRule(TV)
        val theirs = router.rules.single()
        assertEquals("homework", control.look().row(TV)!!.otherRule)
        assertEquals(Text.DEVICE_OTHER_RULE, problem { control.cut(listOf(TV), hour) })
        assertEquals(listOf("tv"), control.cutOthers(hour).leftOut)
        assertEquals(listOf("tv"), control.cutAll(hour).leftOut)
        assertEquals(emptyList<String>(), control.restoreAll().leftOut)
        assertEquals(listOf(theirs), router.rules.toList())
    }

    @Test fun `lost answers and refusals`() {
        router.lostReplies += "create"
        control.cut(listOf(TV), hour)
        assertTrue(Text.NO_REPLY_CHECKING in said)
        assertEquals(1, router.rules.size)
        router.ignored += "delete"
        assertEquals(Text.RESTORE_UNCONFIRMED, problem { control.restore(listOf(TV)) })
        router.ignored.clear()
        router.maxRules = 1
        assertEquals(Text.RULES_FULL, problem { control.cut(listOf(PC), Duration.ofHours(3)) })
        router.ignored += "create"
        router.maxRules = 8
        assertEquals(Text.CUT_UNCONFIRMED, problem { control.cut(listOf(PC), Duration.ofHours(3)) })
        assertEquals(Text.DEVICE_GONE, problem { control.cut(listOf(STRANGER), hour) })
        for (wrong in listOf(Duration.ZERO, Duration.ofDays(31))) assertEquals(Text.CUT_LENGTH_LONG, problem { control.cut(listOf(PC), wrong) })
        for (home in listOf<() -> Home>({ control.cutOthers(Duration.ofDays(7)) }, { control.welcome(listOf(PC), Duration.ofDays(7)) })) {
            assertEquals("only one person can be cut for so long", Text.CUT_LENGTH, problem { home() })
        }
    }

    // --- the Wi-Fi list ----------------------------------------------------------------------

    @Test fun `a device is put on the Wi-Fi list and taken off`() {
        router.allowed = listOf(PHONE.lowercase(), PC.lowercase())
        assertEquals(false, control.look().letsIn(TV))
        val home = control.allow(listOf(TV), true)
        assertEquals(true, home.letsIn(TV))
        assertEquals(listOf(PHONE, PC, TV).map { it.lowercase() }, router.allowed)
        assertEquals(listOf(PHONE, PC), books.kept.single().single().keys.toList())
        control.allow(listOf(TV), true) // nothing to do, so nothing is sent
        assertEquals(1, router.count(FakeRouter.WIFI))
        control.allow(listOf(TV), false)
        assertEquals(listOf(PHONE, PC).map { it.lowercase() }, router.allowed)
    }

    @Test fun `nobody is locked out of the Wi-Fi`() {
        assertEquals(Text.WIFI_OPEN, problem { control.allow(listOf(TV), true) })
        router.allowed = listOf(PHONE, TV)
        books.edit { it.protect(listOf(TV), true) }
        for (key in listOf(PHONE, TV)) assertEquals(Text.WIFI_GUARDED, problem { control.allow(listOf(key), false) })
        assertEquals(Text.OWN_DEVICE_UNKNOWN, problem { control(own = null).allow(listOf(PC), false) })
        router.allowed = listOf(PC)
        assertEquals(Text.WIFI_LAST, problem { control.allow(listOf(PC), false) })
        router.allowed = (10..41).map { "00:00:5E:00:53:$it" }
        assertEquals(Text.WIFI_FULL, problem { control.allow(listOf(PC), true) })
        assertEquals(0, router.count(FakeRouter.WIFI))
    }

    @Test fun `a Wi-Fi list that came out wrong is put back`() {
        for (fault in listOf("loses", "opens")) {
            router.allowed = listOf(PHONE, PC)
            router.wifiFault = fault
            assertEquals(fault, Text.WIFI_UNCONFIRMED, problem { control.allow(listOf(TV), true) })
            assertEquals(fault, listOf(PHONE, PC), router.allowed)
        }
        router.wifiFault = "ignored"
        assertEquals(Text.WIFI_UNCONFIRMED, problem { control.allow(listOf(TV), true) })
        router.wifiFault = "no answer" // as when the Wi-Fi restarts
        assertEquals(true, control.allow(listOf(TV), true).letsIn(TV))
    }

    /** On a router that keeps a list while it is not in use, and on one that forgets it. */
    private fun eachRouter(test: () -> Unit) {
        for (forgets in listOf(false, true)) {
            router.wifiForgets = forgets
            router.allowed = listOf(PHONE, PC, TV)
            router.hosts.removeAll { it.mac == STRANGER }
            books.book = Book()
            test()
            router.allowed = null
            router.resting = emptyList()
            control.look()
            books.open = null
        }
    }

    @Test fun `the Wi-Fi is opened to a guest and closed again`() = eachRouter {
        var home = control.openWifi(hour)
        assertNull(router.allowed)
        assertEquals(pace.clock().plus(hour).withNano(0), home.wifiUntil?.withNano(0))
        assertTrue(home.wifi.isEmpty() && home.hasList && home.letsIn(TV) == true && home.letsIn(STRANGER) == false)
        router.hosts += FakeRouter.Host(STRANGER, "visitor", "192.168.1.60")
        assertTrue(STRANGER in control.look().shutOut.map { it.device.key })
        home = control.allow(listOf(STRANGER), true)
        assertFalse(STRANGER in home.shutOut.map { it.device.key })
        assertEquals("still set", pace.clock().plus(hour).withNano(0), home.wifiUntil?.withNano(0))
        assertNull(router.allowed)
        home = control.closeWifi()
        assertEquals(listOf(PHONE, PC, TV, STRANGER), router.allowed)
        assertTrue(home.wifiOff.isEmpty() && home.wifi.isNotEmpty() && books.open == null)
    }

    @Test fun `an open Wi-Fi never closes on this phone or a protected device`() = eachRouter {
        router.allowed = listOf(PC, TV)
        control.openWifi(null)
        val sent = router.count(FakeRouter.WIFI)
        assertEquals(Text.WIFI_LOCKOUT, problem { control.closeWifi() })
        assertEquals(Text.OWN_DEVICE_UNKNOWN, problem { control(own = null).closeWifi() })
        assertEquals(sent, router.count(FakeRouter.WIFI))
        control.allow(listOf(PHONE), true)
        control.allow(listOf(TV), false)
        books.edit { it.protect(listOf(TV), true) }
        assertEquals(Text.WIFI_LOCKOUT, problem { control.closeWifi() })
        books.edit { it.protect(listOf(TV), false) }
        assertEquals(listOf(TV), control.look().shutOut.map { it.device.key }.filter { it in listOf(PC, TV, PHONE) })
        control.closeWifi()
        assertEquals(listOf(PC, PHONE), router.allowed)
    }

    @Test fun `a list that keeps devices out is never used the other way round`() {
        router.wifiPolicy = 0
        router.allowed = listOf(PC)
        assertTrue(control.look().run { wifiBlocks && !hasList })
        for (on in listOf(true, false)) {
            if (!on) {
                router.resting = listOf(PC)
                router.allowed = null
            }
            assertEquals(Text.WIFI_NO_LIST, problem { control.openWifi(null) })
            assertEquals(Text.WIFI_NO_LIST, problem { control.closeWifi() })
            assertEquals(Text.WIFI_OPEN, problem { control.allow(listOf(TV), true) })
        }
        assertEquals(0, router.count(FakeRouter.WIFI))
    }

    @Test fun `opening or closing that went wrong is undone`() {
        val all = listOf(PHONE, PC, TV)
        for (fault in listOf("loses", "ignored")) {
            router.allowed = all
            router.wifiFault = fault
            assertEquals(fault, Text.WIFI_UNCONFIRMED, problem { control.openWifi(hour) })
            assertEquals(fault, all, router.allowed)
            assertNull(fault, books.open)
        }
        control.openWifi(hour)
        for (fault in listOf("loses", "opens", "ignored")) {
            router.wifiFault = fault
            assertEquals(fault, Text.WIFI_UNCONFIRMED, problem { control.closeWifi() })
            assertNull(fault, router.allowed)
            assertEquals(fault, all, router.resting)
        }
        router.wifiFault = "no answer"
        control.closeWifi()
        assertEquals(all, router.allowed)
        for (wrong in listOf(Duration.ZERO, Duration.ofDays(7))) assertEquals(Text.CUT_LENGTH, problem { control.openWifi(wrong) })
    }

    @Test fun `a list that is turned on or off from elsewhere`() {
        router.allowed = listOf(PHONE, PC, TV)
        control.openWifi(hour)
        router.allowed = router.resting
        assertTrue(control.look().run { wifiOff.isEmpty() && wifi.isNotEmpty() && wifiUntil == null })
        assertNull(books.open)
        router.resting = router.allowed!!
        router.allowed = null
        assertTrue("opened on the computer", control.look().wifiOff.isNotEmpty())
        control.closeWifi()
        assertEquals(listOf(PHONE, PC, TV), router.allowed)
        control.openWifi(hour)
        books.open = "{"
        assertTrue("the router still has the list", control.look().run { wifiOff.isNotEmpty() && wifiUntil == null })
    }
}
