package weip

import java.net.HttpURLConnection
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class ChangerTest {
    private val router = FakeRouter()
    private val said = mutableListOf<Text>()
    private val kept = mutableListOf<Outcome>()
    private val waited = mutableListOf<Int>()
    private val asked = mutableListOf<String>()
    private var onWait: (Int) -> Unit = {}
    private val logins = FakeLogins(Login(router.host, FakeRouter.USER, FakeRouter.PASSWORD, null))
    private val pace = FakePace()
    private var seen: () -> PublicIp = { PublicIp(router.ip, true) }

    private val changer = Changer(
        logins = logins,
        net = { asked += it.host; it.openConnection() as HttpURLConnection },
        lookup = { seen() },
        pace = pace,
        emit = { said += it.text },
        record = { kept += it },
        countdown = { waited += it; onWait(it) },
    )

    @After fun close() = router.close()

    private fun problem(action: () -> Unit) = assertThrows(AppError::class.java) { action() }.problem.text

    /** The router allows one admin, so a session left open would keep the owner out. */
    private fun assertLoggedOut() {
        assertNull(router.session)
        assertFalse(Text.LOGOUT_UNCONFIRMED in said)
    }

    // --- linking -----------------------------------------------------------------------

    @Test fun `linking saves the login only after it worked`() {
        logins.forget()
        changer.link(router.host, FakeRouter.USER, FakeRouter.PASSWORD)
        assertEquals(FakeRouter.PASSWORD, logins.saved!!.password)
        assertEquals(64, logins.saved!!.fingerprint!!.length)
        assertLoggedOut()
    }

    @Test fun `a wrong password is tried once and not saved`() {
        logins.forget()
        assertEquals(Text.LOGIN_WRONG, problem { changer.link(router.host, "admin", "wrong") })
        assertEquals(1, router.failures)
        assertNull(logins.saved)
    }

    @Test fun `nothing is sent without a password or to a host outside the house`() {
        assertEquals(Text.PASSWORD_EMPTY, problem { changer.link(router.host, "admin", "") })
        assertEquals(Text.HOST_NOT_LOCAL, problem { changer.link("example.com", "admin", "x") })
        assertTrue(router.calls.isEmpty())
    }

    @Test fun `another device is not mistaken for the router`() {
        router.foreign = true
        assertEquals(Text.ROUTER_UNSUPPORTED, problem { changer.link(router.host, "admin", "x") })
        assertEquals(0, router.count(FakeRouter.LOGIN))
    }

    // --- the saved login ---------------------------------------------------------------

    @Test fun `a saved password that is refused is deleted, never tried again`() {
        logins.saved = Login(router.host, "admin", "old", null)
        assertEquals(Text.SAVED_WRONG, problem { changer.status() })
        assertNull(logins.saved)
        assertEquals(Text.NOT_LINKED, problem { changer.status() })
        assertEquals(1, router.failures)
    }

    @Test fun `a locked router or another admin does not cost the saved password`() {
        router.failures = 3
        assertEquals(Text.LOGIN_LOCKED, problem { changer.status() })
        router.failures = 0
        router.otherAdmin = true
        assertEquals(Text.LOGIN_DUPLICATE, problem { changer.status() })
        assertNotNull(logins.saved)
    }

    @Test fun `a different certificate gets nothing at all`() {
        logins.saved = Login(router.host, FakeRouter.USER, FakeRouter.PASSWORD, "0".repeat(64))
        assertEquals(Text.CERTIFICATE_CHANGED, problem { changer.status() })
        assertEquals("not only: no router here", Text.CERTIFICATE_CHANGED, problem { changer.health() })
        assertTrue(router.calls.isEmpty())
    }

    @Test fun `the certificate seen when linking is accepted later`() {
        changer.link(router.host, FakeRouter.USER, FakeRouter.PASSWORD)
        assertEquals(router.ip, changer.status().public.ip)
    }

    @Test fun `another model needs only an entry in the list`() {
        val opened = mutableListOf<String>()
        val other = RouterModel("other", "Other", "192.168.1.1", "admin") { host, fingerprint, net, seconds ->
            opened += host
            HuaweiHG630(host, fingerprint, net, seconds)
        }
        val both = Changer(logins, { it.openConnection() as HttpURLConnection }, { seen() }, routers = ROUTERS + other)
        both.link(router.host, FakeRouter.USER, FakeRouter.PASSWORD, other)
        assertEquals("other", logins.saved!!.model)
        both.status()
        assertEquals(2, opened.size)
        assertEquals(Text.SAVED_UNREADABLE, problem { changer.status() }) // a model this one does not know
        assertLoggedOut()
    }

    // --- status ------------------------------------------------------------------------

    @Test fun `status shows the active connection and hides the PPPoE login`() {
        router.extraWans += mapOf("ID" to "x", "Name" to "OTHER", "ConnectionType" to "PPP_Routed", "ConnectionStatus" to "Disconnected")
        val status = changer.status()
        assertEquals("INTERNET_TR069_R_PTM2", status.active!!.name)
        assertEquals(1, status.hidden)
        assertFalse("SECRET" in status.toString())
        assertLoggedOut()
    }

    @Test fun `an unreachable router is reported`() {
        router.close()
        assertEquals(Text.ROUTER_UNREACHABLE, problem { changer.status() })
    }

    // --- changing ----------------------------------------------------------------------

    @Test fun `a new address is proven and the router is left logged out`() {
        router.nextIps += "9.8.7.6"
        val outcome = changer.change()
        assertEquals(Outcome("5.6.7.8", "9.8.7.6", listOf(Try.CHANGED)), outcome)
        assertEquals(Text.RESULT_CHANGED to true, outcome.reason to outcome.changed)
        assertEquals(listOf(outcome), kept)
        assertTrue(waited.isEmpty())
        assertEquals(1, router.resets)
        assertTrue(Text.DROPPED in said)
        assertLoggedOut()
    }

    @Test fun `it waits and tries again when the address stays the same`() {
        router.nextIps += listOf("5.6.7.8", "9.8.7.6")
        assertEquals(listOf(Try.SAME, Try.CHANGED), changer.change().tries)
        assertEquals(2, router.resets)
        assertEquals((30 downTo 0).toList(), waited)
    }

    @Test fun `it waits longer each time, stops after four attempts and never restarts the router`() {
        onWait = { assertNull("logged out while it waits", router.session) }
        val outcome = changer.change()
        assertEquals(Outcome("5.6.7.8", "5.6.7.8", List(4) { Try.SAME }), outcome)
        assertEquals(Text.RESULT_SAME, outcome.reason)
        assertEquals((30 downTo 0) + (60 downTo 0) + (180 downTo 0), waited)
        assertEquals(4, router.resets)
        assertEquals(0, router.count(FakeRouter.REBOOT))
        assertLoggedOut()
    }

    @Test fun `a password that is refused later is never tried again`() {
        onWait = { if (it == 0) logins.saved = Login(router.host, FakeRouter.USER, "old", null) }
        assertEquals(Text.SAVED_WRONG, problem { changer.change() })
        assertEquals(1 to 1, router.resets to router.failures)
        assertNull(logins.saved)
        assertEquals(listOf(Outcome("5.6.7.8", "5.6.7.8", listOf(Try.SAME))), kept)
    }

    @Test fun `stop during the pause keeps the result so far`() {
        onWait = { if (it == 20) pace.cancel() }
        val outcome = changer.change()
        assertEquals(listOf(Try.SAME), outcome.tries)
        assertEquals(listOf(outcome), kept)
        assertEquals(0, waited.last())
        assertEquals(1, router.resets)
        assertLoggedOut()
    }

    @Test fun `CGNAT that keeps the public address is explained`() {
        router.ip = "100.64.0.1"
        router.nextIps += (2..5).map { "100.64.0.$it" }
        seen = { PublicIp("5.6.7.8", true) }
        assertEquals(Text.RESULT_CGNAT, changer.change().reason)
    }

    @Test fun `an address that cannot be confirmed is not called a success`() {
        seen = { PublicIp(if (router.resets == 0) router.ip else null, true) }
        router.nextIps += "9.8.7.6"
        val outcome = changer.change()
        assertFalse(outcome.changed)
        assertEquals(Text.RESULT_UNCONFIRMED, outcome.reason)
    }

    @Test fun `nothing is reset when the address before is unknown or hidden`() {
        seen = { PublicIp(null, true) }
        assertEquals(Text.IP_UNKNOWN_BEFORE, problem { changer.change() })
        seen = { PublicIp("5.6.7.8", true, warp = true) }
        assertEquals(Text.WARP_ON, problem { changer.change() })
        assertTrue(router.calls.isEmpty())
    }

    @Test fun `a login that ends in the middle is renewed`() {
        router.nextIps += "9.8.7.6"
        router.expireAfterReset = true
        assertTrue(changer.change().changed)
        assertEquals(1, router.resets)
        assertEquals(2, router.count(FakeRouter.LOGIN))
        assertLoggedOut()
    }

    @Test fun `a reset without an answer is not repeated`() {
        router.nextIps += "9.8.7.6"
        router.dropResetReply = true
        assertTrue(changer.change().changed)
        assertEquals(1, router.resets)
        assertTrue(Text.NO_REPLY_CHECKING in said)
    }

    @Test fun `a rejected token is replaced and the command sent once more`() {
        router.rejectTokens = 1
        router.nextIps += "9.8.7.6"
        assertTrue(changer.change().changed)
        assertEquals(0, router.failures)
    }

    @Test fun `an internet that does not return is reported after logging out`() {
        router.pollsWhenDown = 1000
        assertEquals(Text.DID_NOT_COME_BACK, problem { changer.change() })
        assertEquals(1, router.resets)
        assertEquals("one try to bring it back", 1, router.count(FakeRouter.WAN, "trigger"))
        assertEquals(listOf(Outcome("5.6.7.8", null, listOf(Try.FAILED))), kept)
        assertLoggedOut()
    }

    @Test fun `a line that stays down is brought back`() {
        router.pollsWhenDown = 1000
        router.connectWorks = true
        router.nextIps += "9.8.7.6"
        assertTrue(changer.change().changed)
        assertTrue(Text.BRINGING_BACK in said)
        assertEquals(1, router.count(FakeRouter.WAN, "trigger"))
        assertLoggedOut()
    }

    // --- the quick check -----------------------------------------------------------------

    @Test fun `the quick check says what is wrong without a login`() {
        fun says() = changer.health().message.text
        assertEquals(Text.HEALTH_GOOD, says())
        seen = { PublicIp(null, true) }
        assertEquals(Text.HEALTH_UNSURE, says())
        seen = { PublicIp(null, false) }
        assertEquals(Text.HEALTH_NO_INTERNET, says())
        seen = { PublicIp("5.6.7.8", true, warp = true) }
        assertEquals(Text.WARP_ON, says())
        assertEquals(0, router.count(FakeRouter.LOGIN))
        router.close()
        assertEquals(Text.WARP_ON, says())
        seen = { PublicIp("5.6.7.8", true) }
        assertEquals(Text.HEALTH_NO_ROUTER, says())
        seen = { PublicIp(null, false) }
        assertEquals(Text.HEALTH_NOTHING, says())
    }

    @Test fun `the router is offered where the network says it is`() {
        val nobody = "127.0.0.1:9"
        assertEquals(router.host, changer.elsewhere(nobody, router.host))
        assertNull("it answers where it should", changer.elsewhere(router.host, nobody))
        for (gateway in listOf(null, nobody, "5.6.7.8", "127.0.0.1:8")) assertNull(gateway, changer.elsewhere(nobody, gateway))
        assertFalse("never outside the home", "5.6.7.8" in asked)
        router.foreign = true
        assertNull("not a router that the app knows", changer.elsewhere(nobody, router.host))
        assertEquals(0, router.count(FakeRouter.LOGIN))
    }

    // --- stopping ----------------------------------------------------------------------

    @Test fun `stop ends the waiting and logs out`() {
        pace.onSleep = { it.cancel() }
        assertEquals(Text.CANCELLED, problem { changer.change() })
        assertEquals(1, router.resets)
        assertLoggedOut()
    }

    @Test fun `stop during the first check leaves the internet alone`() {
        seen = { pace.cancel(); PublicIp(router.ip, true) }
        assertEquals(Text.CANCELLED, problem { changer.change() })
        assertEquals(0, router.resets)
        assertLoggedOut()
    }

    // --- restarting --------------------------------------------------------------------

    @Test fun `restart is sent once, and it waits until the router is back`() {
        assertEquals(Text.REBOOT_DONE, changer.reboot())
        assertEquals(1, router.count(FakeRouter.REBOOT))
        assertEquals(Text.REBOOTING, said.last())
        router.restarts = 0
        assertEquals(Text.REBOOT_UNSEEN, changer.reboot())
        router.restarts = Int.MAX_VALUE
        assertEquals(Text.REBOOT_NOT_BACK, problem { changer.reboot() })
        assertEquals(3, router.count(FakeRouter.REBOOT))
    }

    @Test fun `stop ends only the waiting for a restart`() {
        pace.onSleep = { it.cancel() }
        assertEquals(Text.REBOOTING, changer.reboot())
        assertEquals(1, router.count(FakeRouter.REBOOT))
    }
}
