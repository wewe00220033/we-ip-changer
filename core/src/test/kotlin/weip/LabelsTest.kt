package weip

import java.net.HttpURLConnection
import java.time.Duration
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import weip.FakeRouter.Companion.KID
import weip.FakeRouter.Companion.PHONE
import weip.FakeRouter.Companion.STRANGER
import weip.FakeRouter.Companion.TV

/** Names that are given on the phone and on the computer, with the router between them. */
class LabelsTest {
    private val router = FakeRouter()
    private val pace = FakePace()
    private val books = FakeBooks()
    private val theirs = FakeBooks() // what the computer remembers

    private fun control(books: Books) = Control(
        Sessions(FakeLogins(Login(router.host, FakeRouter.USER, FakeRouter.PASSWORD, null)), { it.openConnection() as HttpURLConnection }),
        books, FakeRouter.PHONE_IP, pace,
    )

    private val control = control(books)
    private val computer = control(theirs)

    @Before fun follow() { router.clock = { pace.clock() } }

    @After fun close() {
        assertNull("logged out", router.session)
        router.close()
    }

    private fun label(mac: String) = router.hosts.first { it.mac == mac }.label

    private fun type(mac: String, label: String) { router.hosts.first { it.mac == mac }.label = label }

    private fun writes() = router.count(FakeRouter.DEVICES, "update")

    private fun name(mac: String, name: String, on: FakeBooks = books) = on.edit { it.rename(listOf(mac), name) }

    // --- how a name is written ---------------------------------------------------------

    /** The Windows program has the same list in test_labels.py. */
    @Test fun `every name fits the router and comes back`() {
        val written = mapOf(
            "Sam" to "Sam-weip1", "Sam Phone" to "Sam-Phone-weips1", "Sam-Phone" to "Sam-Phone-weip1",
            "أحمد" to "ypg6hty-weipa1", "موبايل ماما سامسونج" to "4ptmrr7n4eqohr7dy4qnhr7d2ptojta-weipa1",
            "Tom's TV" to "krxw2j3tebkfm-weipa1", "a--b" to "mews2yq-weipa1", "گوشی علی" to "3kx5tcgywtnyyigyxhmyjw4m-weipu1",
            "😀 Mona" to "6cpzrabajvxw4yi-weipu1", "x-weip1" to "x-weip1-weip1", "7" to "7-weip1",
        )
        for ((name, label) in written) {
            assertEquals(name, label, Labels.write(name))
            assertEquals(label, name, Labels.read(label))
        }
        val all = java.nio.charset.Charset.forName("windows-1256").let { String(ByteArray(128) { i -> (i + 128).toByte() }, it) }
        for (part in all.filterNot { it.isWhitespace() || unmarked("$it").isEmpty() }.chunked(20)) {
            assertEquals(part, Labels.read(Labels.write(part)!!))
        }
    }

    @Test fun `labels that mean something else`() {
        assertNull(Labels.write("أ".repeat(40)))
        assertNull(Labels.write(""))
        assertEquals("Sam-weip3", Labels.write("Sam", setOf("sam-weip1", "sam-weip2")))
        assertEquals("android-12-x-weipn1", Labels.writeNone("android_12 (x)"))
        assertEquals("", Labels.read(Labels.writeNone("")!!))
        val foreign = listOf("", "Sam", "Laptop-w10", "Sam-weip", "Sam-weip0", "Sam-weips1", "Sam-weipa1", "a b-weip1", "-weip1", "Sam-weip١", "a8-weipa1", "YPG6HTY-weipa1")
        for (one in foreign) assertNull(one, Labels.read(one))
    }

    // --- from one program to the other ---------------------------------------------------

    @Test fun `a name goes to the computer and back`() {
        control.look()
        computer.look()
        name(PHONE, "أحمد")
        assertEquals(NameAt.SHARED, control.look().row(PHONE)!!.nameAt)
        assertEquals("ypg6hty-weipa1", label(PHONE))
        assertEquals("أحمد", computer.look().row(PHONE)!!.name)
        name(PHONE, "Sam Phone", theirs)
        computer.look()
        assertEquals("Sam Phone", control.look().row(PHONE)!!.name)
        val before = writes()
        control.look()
        computer.look()
        assertEquals("nothing is written while nothing changes", before, writes())
        assertTrue(router.rules.isEmpty())
    }

    @Test fun `taking a name away goes there too`() {
        name(TV, "Sam")
        control.look()
        computer.look()
        name(TV, "")
        assertEquals("tv", control.look().row(TV)!!.name)
        val row = computer.look().row(TV)!!
        assertEquals("tv", row.name)
        assertFalse(row.named)
        assertNull(row.nameAt)
        name(TV, "Sam")
        control.look()
        books.edit { it.forget(listOf(TV)) }
        control.look()
        assertFalse(computer.look().row(TV)!!.named)
    }

    @Test fun `one person with two devices`() {
        books.edit { it.rename(listOf(TV, KID), "Sam") }
        control.look()
        assertEquals(setOf("Sam-weip1", "Sam-weip2"), setOf(label(TV), label(KID)))
        assertEquals(setOf(TV, KID), computer.look().row(TV)!!.mates.toSet())
        name(TV, "Kim")
        control.look()
        name(TV, "Sam")
        name(KID, "Kim")
        control.look()
        val home = computer.look()
        assertEquals("Sam" to "Kim", home.row(TV)!!.name to home.row(KID)!!.name)
    }

    @Test fun `a second device that joins a person later`() {
        name(TV, "Sam")
        control.look()
        name(KID, "sam")
        val home = control.look()
        assertEquals("the router does not see capitals", "sam-weip2", label(KID))
        assertEquals(NameAt.SHARED, home.row(KID)!!.nameAt)
    }

    @Test fun `the first time after the update`() {
        type(PHONE, "Old-Name")
        type(TV, "Living-Room")
        books.book = Book(names = mapOf(PHONE to "Sam"), known = setOf(PHONE, TV))
        val home = control.look()
        assertEquals("Sam-weip1", label(PHONE))
        assertEquals("Living-Room", home.row(TV)!!.name)
        assertEquals("nobody asked to change that one", "Living-Room", label(TV))
        theirs.book = Book(names = mapOf(PHONE to "Older"))
        assertEquals("what a program wrote is newer", "Sam", computer.look().row(PHONE)!!.name)
    }

    @Test fun `names typed on the page of the router, and one that it forgot`() {
        name(TV, "Sam")
        control.look()
        type(TV, "By-Hand")
        assertEquals("By-Hand", control.look().row(TV)!!.name)
        type(TV, "")
        assertEquals("By-Hand", control.look().row(TV)!!.name)
        assertEquals("By-Hand-weip1", label(TV))
        type(TV, "tv") // what it calls itself, which is no choice of the user
        assertEquals("By-Hand", control.look().row(TV)!!.name)
        assertEquals("By-Hand-weip1", label(TV))
    }

    @Test fun `a change here wins until it is sent`() {
        control.look()
        name(TV, "Theirs", theirs)
        computer.look()
        name(TV, "Mine")
        control.look()
        assertEquals("Mine", computer.look().row(TV)!!.name)
    }

    // --- what must not happen ------------------------------------------------------------

    @Test fun `a device in a rule waits`() {
        control.cut(listOf(TV), Duration.ofHours(1))
        name(TV, "Sam")
        router.hosts.first { it.mac == KID }.ruled = true
        name(KID, "Kid")
        val home = control.look()
        assertEquals(listOf(NameAt.RULE, NameAt.RULE), listOf(home.row(TV)!!.nameAt, home.row(KID)!!.nameAt))
        assertEquals(0, writes())
        control.restore(listOf(TV))
        assertEquals("only a list that somebody asked for sends names", 0, writes())
        assertEquals(NameAt.SHARED, control.look().row(TV)!!.nameAt)
        assertEquals(1, writes())
    }

    @Test fun `a router that does not take it is asked once`() {
        for ((number, fault) in listOf("refused", "mangled", "ignored").withIndex()) {
            router.namesFault = fault
            name(TV, "Sam$number")
            repeat(3) { control.look() }
            val row = control.look().row(TV)!!
            assertEquals(fault, "Sam$number" to NameAt.REFUSED, row.name to row.nameAt)
            assertEquals(fault, number + 1, writes())
        }
        router.namesFault = ""
        name(TV, "أ".repeat(40))
        assertEquals("too long", NameAt.REFUSED, control.look().row(TV)!!.nameAt)
        assertEquals(3, writes())
    }

    @Test fun `no answer is looked at again`() {
        router.namesFault = "no answer"
        name(TV, "Sam")
        assertEquals("it had arrived", NameAt.SHARED, control.look().row(TV)!!.nameAt)
        control.look()
        assertEquals(1 to emptySet<String>(), writes() to books.book.unsent)
        router.namesFault = "lost"
        name(TV, "Kim")
        assertEquals(NameAt.SOON, control.look().row(TV)!!.nameAt)
        router.namesFault = ""
        assertEquals(NameAt.SHARED, control.look().row(TV)!!.nameAt)
    }

    @Test fun `no name from the router ends a protection`() {
        books.book = Book(names = mapOf(TV to "Sam", KID to "Sam"), guarded = setOf(TV))
        assertTrue(control.look().row(KID)!!.guarded)
        type(TV, "Kim-weip1")
        type(KID, "Else-weip1")
        val home = control.look()
        assertEquals("Else", home.row(KID)!!.name)
        assertTrue(home.row(TV)!!.guarded && home.row(KID)!!.guarded)
        // The same for what shares a card with this phone.
        books.edit { it.rename(listOf(PHONE, STRANGER), "Me") }
        router.hosts += FakeRouter.Host(STRANGER, "x", "192.168.1.30")
        control.look()
        type(STRANGER, "Other-weip1")
        assertTrue(control.look().row(STRANGER)!!.guarded)
    }

    @Test fun `a new device that was named on the computer is no stranger`() {
        control.look()
        router.hosts += FakeRouter.Host(STRANGER, "x", "192.168.1.30").apply { label = "Aunt-weip1" }
        val home = control.look()
        assertEquals("Aunt", home.row(STRANGER)!!.name)
        assertTrue(home.strangers.isEmpty())
    }

    @Test fun `a device that was taken off the list comes back with a name`() {
        control.look()
        books.edit { it.forget(listOf(KID)) }
        assertNull(control.look().row(KID))
        type(KID, "Aunt-weip1")
        val row = control.look().row(KID)!!
        assertEquals("with everything that the router knows", "Aunt" to "192.168.1.10", row.name to row.device.ip)
    }

    @Test fun `what a device calls itself is never read as a name, and letters stay letters`() {
        router.hosts += FakeRouter.Host(STRANGER, "هاتف 😀", "192.168.1.30")
        name(STRANGER, "Sam")
        control.look()
        assertEquals("the router got the rest as it was", "Sam-weip1", label(STRANGER))
        router.hosts += FakeRouter.Host("00:00:5E:00:53:44", "Kim-weip1", "192.168.1.44")
        assertFalse(control.look().row("00:00:5E:00:53:44")!!.named)
    }

    @Test fun `the book keeps what is known about the router`() {
        val book = Book(names = mapOf(TV to "أحمد"), heard = mapOf(TV to "x"), unsent = setOf(KID))
        assertEquals(book, Book.of(book.toText()))
        assertEquals(Book(), Book.of("""{"names":{},"protected":[],"known":[],"hidden":[]}"""))
    }
}
