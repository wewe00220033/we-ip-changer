package weip

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class PiecesTest {
    @Test fun `the password is hashed exactly as the Windows program does it`() = assertEquals(
        "1abd752c98d721c831f04b9a372baf891cb4836b51a68168bef6d8d4f7540cc6",
        hashPassword("admin", "pässword-1", Csrf("p0", "t0")),
    )

    @Test fun `addresses are read strictly`() {
        assertEquals("1.2.3.4", cleanIpv4(" 1.2.3.4\n"))
        for (bad in listOf(null, "", "0.0.0.0", "1.2.3", "1.2.3.256", "1.2.3.4.5", "a.b.c.d", "1.2.3.-4", "١.٢.٣.٤")) {
            assertEquals("$bad", "", cleanIpv4(bad))
        }
    }

    @Test fun `only part of 100-x is CGNAT`() {
        for (ip in listOf("100.64.0.1", "100.127.255.254")) assertEquals(ip, Kind.CGNAT, kindOf(ip))
        for (ip in listOf("100.63.0.1", "100.128.0.1", "5.6.7.8", "172.32.0.1")) assertEquals(ip, Kind.PUBLIC, kindOf(ip))
        for (ip in listOf("10.0.0.1", "172.16.0.1", "192.168.1.1")) assertEquals(ip, Kind.PRIVATE, kindOf(ip))
        assertEquals(Kind.NONE, kindOf(""))
    }

    @Test fun `the login is only sent to an address inside the house`() {
        for (host in listOf("192.168.1.1", "10.0.0.138", "192.168.1.1:8443")) assertTrue(host, isHome(host))
        for (host in listOf("5.6.7.8", "100.64.0.1", "example.com", "", "192.168.1.1@example.com", "192.168.1.1/x", "192.168.1.1:x")) {
            assertFalse(host, isHome(host))
        }
    }

    @Test fun `JSON is written so that a simple reader understands it`() {
        val text = toJson(mapOf("a/b" to "x\"\\\nش/", "n" to 2, "d" to mapOf("ID" to "I.1.")))
        assertEquals("{\"a/b\":\"x\\\"\\\\\\u000a\\u0634/\",\"n\":2,\"d\":{\"ID\":\"I.1.\"}}", text)
        assertEquals("x\"\\\nش/", JSONObject(text).getString("a/b"))
    }

    @Test fun `replies are read with and without their guard`() {
        assertEquals(1, (unwrapJson("while(1); /*{\"a\":1}*/") as JSONObject).getInt("a"))
        assertEquals(2, (unwrapJson("[1,2]") as JSONArray).length())
        for (bad in listOf("", "<html></html>", "while(1); /*")) {
            val error = assertThrows(bad, AppError::class.java) { unwrapJson(bad) }
            assertEquals(Text.REPLY_UNREADABLE, error.problem.text)
        }
    }

    private val internet = Connection("1", "a", true, true, "Connected", true, "5.6.7.8")

    private fun problem(vararg connections: Connection) =
        assertThrows(AppError::class.java) { pick(connections.toList()) }.problem.text

    @Test fun `only a working PPPoE internet connection is picked`() {
        val phone = internet.copy(id = "2", name = "voice", carriesInternet = false)
        val bridge = internet.copy(id = "3", name = "bridge", isPpp = false)
        val down = internet.copy(id = "4", name = "down", connected = false)
        val second = internet.copy(id = "5", name = "b")
        assertEquals(internet, pick(listOf(phone, bridge, down, internet)))
        assertEquals("5", pick(listOf(internet, second.copy(default = true))).id)
        assertEquals(Text.WAN_NONE, problem(phone, bridge, down))
        assertEquals(Text.WAN_SEVERAL, problem(internet, second))
    }

    private fun ask(vararg bodies: String?) =
        PublicLookup(bodies.indices.map { "$it" }, 2) { bodies[it.toInt()] }.ask()

    @Test fun `an address needs two services that agree`() {
        assertEquals("5.6.7.8", ask("5.6.7.8\n", null, "9.9.9.9", "x=1\nip=5.6.7.8\nwarp=off").ip)
        val split = ask("5.6.7.8", "9.9.9.9", null, "<html>")
        assertNull(split.ip)
        assertTrue(split.online)
        assertFalse(ask(null, null, "error").online)
    }

    @Test fun `a tunnel that hides the address is noticed`() {
        assertTrue(ask("5.6.7.8", "5.6.7.8", "ip=5.6.7.8\nwarp=on").warp)
        assertFalse(ask("5.6.7.8", "5.6.7.8", "ip=5.6.7.8\nwarp=off").warp)
    }

    @Test fun `a login never shows its password`() =
        assertFalse("secret" in Login("192.168.1.1", "admin", "secret", null).toString())
}
