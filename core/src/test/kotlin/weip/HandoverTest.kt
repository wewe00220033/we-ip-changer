package weip

import java.util.Base64
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class HandoverTest {
    private val one = "00:00:5E:00:53:01"
    private val two = "00:00:5E:00:53:02"
    private val three = "00:00:5E:00:53:03"
    private val four = "00:00:5E:00:53:04"
    private val away = "00:00:5E:00:53:55"
    private val real = Handover.of(FakeRouter.HANDOVER)

    private fun packed(text: String) = Base64.getUrlEncoder().withoutPadding().encodeToString(text.toByteArray())

    private fun refused(packed: String?) = assertEquals(packed, Text.HANDOVER_DAMAGED, assertThrows(AppError::class.java) { Handover.of(packed) }.problem.text)

    @Test fun `what the computer sends is read`() {
        assertEquals(mapOf(two to "أحمد", three to "أحمد", four to "التليفزيون / TV+ \uD83D\uDCFA"), real.names)
        assertEquals(setOf(one, two), real.guarded)
        val book = Book().take(real)
        assertEquals(real.names, book.names)
        assertEquals(real.guarded, book.guarded)
        assertEquals("a first list still has nothing new in it", emptySet<String>(), book.known)
        assertEquals("one person", 1, Home.named(listOf(Row(Device(two)), Row(Device(three))), book).map { it.mates.toSet() }.distinct().size)
    }

    @Test fun `it only adds`() {
        val old = Book(mapOf(two to "Phone", away to "Aunt"), setOf(away), setOf(one, two, away), setOf(four), setOf(one, two))
        val book = old.take(real)
        assertEquals(old.names + real.names, book.names)
        assertEquals(setOf(away, one, two), book.guarded)
        assertEquals(old.known, book.known)
        assertTrue("a name brings a device back to the list", book.hidden.isEmpty())
        assertTrue("nobody that the user knows is new", book.fresh.isEmpty())
        assertEquals(old, old.take(Handover(emptyMap(), emptySet())))
    }

    @Test fun `the user reads what changes`() {
        val old = Book(mapOf(two to "Phone", four to "التليفزيون / TV+ \uD83D\uDCFA"), setOf(two))
        val news = real.news(old)
        assertEquals(listOf("أحمد"), news.named)
        assertEquals(listOf("Phone" to "أحمد"), news.renamed)
        assertEquals("without a name, the address", listOf(one), news.guarded)
        assertFalse(news.isEmpty)
        val only = Handover(mapOf(two to "New"), emptySet()).news(old)
        assertEquals("changed, not added", listOf("Phone" to "New") to emptyList<String>(), only.renamed to only.named)
        assertTrue("a second time nothing is left", real.news(old.take(real)).isEmpty)
        assertEquals(listOf("أحمد", "التليفزيون / TV+ \uD83D\uDCFA"), real.news(Book()).named)
    }

    @Test fun `a protected device is not new when it joins`() {
        val book = Book(known = setOf(away)).take(real).meet(setOf(one, "00:00:5E:00:53:78"), emptySet())
        assertEquals(setOf("00:00:5E:00:53:78"), book.fresh)
    }

    @Test fun `any website could send such a link`() {
        val good = """{"v":1,"names":{"$one":"x"},"protected":[]}"""
        assertEquals(mapOf(one to "x"), Handover.of(packed(good)).names)
        assertEquals("spelled as elsewhere", mapOf(one to "x y"), Handover.of(packed(good.replace(one, "00-00-5e-00-53-01").replace("\"x\"", "\" x \u200F y\""))).names)
        for (bad in listOf(
            "", "x", "[]", "{}", good.dropLast(1), good.replace("1,", "2,"), good.replace(one, "FF:FF:FF:FF:FF:FF"), good.replace(one, "00"),
            good.replace("\"x\"", "5"), good.replace("\"x\"", "\" \""), good.replace("\"x\"", "\"${"x".repeat(201)}\""), good.replace("[]", "[1]"),
            good.replace("[]", "[\"x\"]"), good.replace("[]", "{}"), good.replace("{\"$one\":\"x\"}", "[]"),
        )) refused(packed(bad))
        for (bad in listOf(null, "%%%", "a", good, packed(good.replace("\"x\"", "\"x\"" + " ".repeat(100_000))))) refused(bad)
    }
}
