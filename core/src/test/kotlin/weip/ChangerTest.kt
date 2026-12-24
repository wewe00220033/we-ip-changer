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
    private val logins = FakeLogins(Login(router.host, FakeRouter.USER, FakeRouter.PASSWORD, null))
    private val pace = FakePace()
    private var seen: () -> PublicIp = { PublicIp(router.ip, true) }

    private val changer = Changer(
        logins = logins,
        net = { it.openConnection() as HttpURLConnection },
        lookup = { seen() },
        pace = pace,
        emit = { said += it.text },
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
        assertEquals(Outcome(true, "5.6.7.8", "9.8.7.6", 1, Text.RESULT_CHANGED), changer.change())
        assertEquals(1, router.resets)
        assertTrue(Text.DROPPED in said)
        assertLoggedOut()
    }

    @Test fun `it tries again when the address stays the same`() {
        router.nextIps += listOf("5.6.7.8", "9.8.7.6")
        assertEquals(2, changer.change().attempts)
        assertEquals(2, router.resets)
    }

    @Test fun `it stops after three attempts and never restarts the router`() {
        assertEquals(Outcome(false, "5.6.7.8", "5.6.7.8", 3, Text.RESULT_SAME), changer.change())
        assertEquals(3, router.resets)
        assertEquals(0, router.count(FakeRouter.REBOOT))
        assertLoggedOut()
    }

    @Test fun `CGNAT that keeps the public address is explained`() {
        router.ip = "100.64.0.1"
        router.nextIps += listOf("100.64.0.2", "100.64.0.3", "100.64.0.4")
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
        assertLoggedOut()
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

    @Test fun `restart is sent once`() {
        changer.reboot()
        assertEquals(1, router.count(FakeRouter.REBOOT))
        assertEquals(Text.REBOOTING, said.last())
    }
}
