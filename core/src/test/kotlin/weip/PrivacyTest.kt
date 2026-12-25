package weip

import java.net.URLDecoder
import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** What may leave the phone, and the history that stays on it. */
class PrivacyTest {
    private fun clean(text: String) = Cleaner(listOf("pä(ss"), listOf("Mona", "Mona's TV", "منى", "x")).clean(text)

    @Test fun `private values are taken out, and the same address keeps its number`() {
        assertEquals("[IP-1] → [IP-2], [IP-1]", clean("41.1.1.9 → 100.64.0.9, 41.1.1.9"))
        assertEquals("⁨[IP-1]⁩", clean("⁨41.1.1.9⁩"))
        assertEquals("[IP-1] [IP-1] [IP-2]", clean("2001:DB8::1 2001:db8::1 2001:db8:0:0:0:0:0:2"))
        assertEquals("[MAC] [MAC] [MAC]", clean("00:00:5e:00:53:01 00-00-5E-00-53-01 00005E005301"))
        assertEquals("a [password] b", clean("a pä(ss b"))
        assertEquals("[device], [device] و[device]؟ ([device])", clean("Mona's TV, Mona و[device]؟ (منى)"))
        assertEquals("nothing twice", clean("Mona 41.1.1.9"), clean(clean("Mona 41.1.1.9")))
    }

    @Test fun `what tells nothing about the user stays`() {
        for (text in listOf(
            "192.168.1.1", "10.0.0.138", "[10:00:05]", "2026-12-25 16:58:42", "0.4.0", "INTERNET_TR069_R_PTM2", "Monaco", "x", "HG630 V2", "123456",
        )) assertEquals(text, clean(text))
    }

    @Test fun `a report is a link with the title and the steps`() {
        val body = Report.body("What?", "App 0.4.0", "Android 15", listOf("• a & b", "• ج"))
        val link = Report.link("Problem: ", body)
        assertTrue(link, link.startsWith("https://github.com/wewe00220033/we-ip-changer/issues/new?title=Problem%3A%20&body="))
        assertEquals(body, URLDecoder.decode(link.substringAfter("&body="), "UTF-8"))
    }

    @Test fun `a long report loses its oldest steps and nothing else`() {
        val body = Report.body("What?", "App", "Android", (1..200).map { "• خطوة رقم $it" })
        val link = Report.link("P", body)
        val sent = URLDecoder.decode(link.substringAfter("&body="), "UTF-8")
        assertTrue("${link.length}", link.length in 5000..6100)
        assertTrue(sent, sent.startsWith("What?") && "رقم 200\n```" in sent && "رقم 1\n" !in sent)
    }

    // --- the history ---------------------------------------------------------------------

    private val event = Event("2026-03-02 20:05", "5.6.7.8", "9.8.7.6", listOf(Try.SAME, Try.CHANGED), true)
    private val failed = Event("2026-02-24 08:00", "5.6.7.8", null, listOf(Try.FAILED), false)

    @Test fun `an event survives being written, also one from an older version`() {
        for (one in listOf(event, failed)) assertEquals(one, Event.of(one.toLine()))
        assertEquals(event.copy(tries = emptyList()), Event.of("2026-03-02 20:05\ttrue\t5.6.7.8\t9.8.7.6"))
        assertNull(Event.of("damaged"))
    }

    @Test fun `days are counted with today`() {
        val today = LocalDate.of(2026, 3, 2)
        val all = listOf(event, failed)
        assertEquals(listOf(event), all.since(1, today))
        assertEquals(listOf(event), all.since(6, today))
        assertEquals(all, all.since(7, today))
        assertEquals(all, all.since(0, today))
        assertTrue(all.since(1, today.plusDays(1)).isEmpty())
    }

    @Test fun `the table can be read by a spreadsheet`() {
        val rows = listOf(event, failed).toCsv { if (it.changed) "changed" else "tried, \"same\"" }
        assertEquals(
            "\uFEFFtime,event,before,after,attempts,result,each_attempt\r\n" +
                "2026-03-02 20:05,changed,5.6.7.8,9.8.7.6,2,changed,same changed\r\n" +
                "2026-02-24 08:00,\"tried, \"\"same\"\"\",5.6.7.8,,1,failed,failed\r\n",
            rows,
        )
        assertFalse("null" in rows)
    }
}
