package weip

import java.net.InetAddress
import java.net.ServerSocket
import java.util.Base64
import kotlin.concurrent.thread
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** The other half of test_phone.py: what the program on the computer is asked, and what its answers mean. */
class ComputerTest {
    private val server = ServerSocket(0, 5, InetAddress.getByName("127.0.0.1"))
    private val key = "ab12".repeat(16)
    private val computer = Computer("http://127.0.0.1:${server.localPort}", key)
    private val net = Net { throw UnsupportedOperationException() }
    private var heard = ""

    private val asr = PrayerPlan(listOf(Slot("asr", anchor = Sky.ASR)), keys = listOf(FakeRouter.TV), id = "one", updated = 5)
    private val book = PrayerBook(plans = listOf(asr))

    @After fun close() = server.close()

    private fun answers(status: String, body: String) = thread {
        server.accept().use { line ->
            val input = line.getInputStream().buffered()
            val head = StringBuilder()
            while (!head.endsWith("\r\n\r\n")) head.append(input.read().toChar())
            val size = Regex("Content-Length: (\\d+)").find(head)!!.groupValues[1].toInt()
            heard = "$head" + String(ByteArray(size) { input.read().toByte() })
            line.getOutputStream().write("HTTP/1.0 $status\r\nContent-Type: application/json\r\n\r\n$body".toByteArray())
        }
    }

    private fun refused(status: String, body: String = "{}"): Text {
        val done = answers(status, body)
        return assertThrows(AppError::class.java) { computer.together(book, net) }.problem.text.also { done.join() }
    }

    @Test fun `both have the same afterwards`() {
        val theirs = book.copy(plans = listOf(asr.copy(name = "صلاة", updated = 9)), own = listOf(FakeRouter.KID))
        val done = answers("200 OK", toJson(mapOf("prayers" to theirs.toMap(), "ready" to true)))
        val answer = computer.together(book.copy(made = mapOf("one" to Made(5))), net)
        done.join()
        assertTrue(answer.ready)
        assertEquals(theirs, answer.book)
        assertTrue(heard, heard.startsWith("POST /api/prayer/override HTTP/1.0\r\nHost: 127.0.0.1:${server.localPort}\r\nX-WE-IP: 1\r\nX-WE-IP-Key: $key\r\n"))
        val sent = JSONObject(heard.substringAfter("\r\n\r\n"))
        assertEquals("what this phone has done is its own business", book, PrayerBook.read(sent))
        assertFalse(sent.has("made"))
    }

    @Test fun `every other answer has its reason`() {
        assertEquals(Text.COMPUTER_KEY, refused("401 Unauthorized"))
        assertEquals(Text.COMPUTER_SILENT, refused("404 Not Found"))
        assertEquals(Text.HANDOVER_DAMAGED, refused("200 OK", """{"problem":"damaged"}"""))
        assertEquals(Text.HANDOVER_DAMAGED, refused("200 OK", """{"prayers":{"schema":2},"ready":true}"""))
        assertEquals(Text.HANDOVER_DAMAGED, refused("200 OK", "<html>"))
        server.close()
        assertEquals("turned off", Text.COMPUTER_SILENT, assertThrows(AppError::class.java) { computer.together(book, net) }.problem.text)
    }

    @Test fun `the link brings the plans and the key`() {
        fun link(vararg more: Pair<String, Any>) = Base64.getUrlEncoder().withoutPadding()
            .encodeToString(toJson(mapOf("v" to 1, "names" to emptyMap<String, String>(), "protected" to emptyList<String>()) + more).toByteArray())
        val given = Handover.of(link("from" to "http://192.168.1.5:8080", "pass" to key, "prayers" to book.toMap()))
        assertEquals(book to key, given.prayers to given.key)
        val old = Handover.of(link())
        assertNull(old.prayers)
        assertNull(old.key)
        assertNull("no key of ours looks like that", Handover.of(link("pass" to "x\r\nHost: other")).key)
        assertThrows(AppError::class.java) { Handover.of(link("prayers" to mapOf("schema" to 1))) }
        val back = Handover.back("http://192.168.1.5:8080", Agenda(), emptySet(), book)
        val sent = JSONObject(String(Base64.getUrlDecoder().decode(back.substringAfter("#take="))))
        assertEquals(book, PrayerBook.read(sent.getJSONObject("prayers")))
    }

    @Test fun `what is different is told`() {
        val isha = asr.copy(id = "two", slots = listOf(Slot("isha", anchor = Sky.ISHA)))
        assertTrue("saved again without a change", book.news(book.copy(plans = listOf(asr.copy(updated = 99)))).isEmpty)
        val news = book.news(PrayerBook(plans = listOf(isha), notice = 5, paused = 7))
        assertEquals(listOf(isha) to listOf(asr), news.more to news.less)
        assertTrue(news.place && news.marks)
    }
}
