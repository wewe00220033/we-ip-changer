package weip

import java.io.File
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class UpdatesTest {
    @get:Rule val folder = TemporaryFolder()

    private val file = "a pretend app".toByteArray()
    private fun list(vararg entries: String) =
        Updates(FakeWeb(mapOf(FakeWeb.LIST to entries.joinToString(",", "[", "]").toByteArray())))

    private fun problem(action: () -> Unit) = assertThrows(AppError::class.java) { action() }.problem.text

    @Test fun `versions are compared as numbers`() {
        assertTrue(isNewer("0.1.10", "0.1.9"))
        assertTrue(isNewer("1.0", "0.9.9"))
        assertFalse(isNewer("0.1.2", "0.1.2"))
        assertFalse(isNewer("0.1", "0.1.0"))
        assertFalse(isNewer("0.1.1", "0.1.2"))
        assertFalse(isNewer("latest", "0.1.2"))
    }

    @Test fun `the newest Android release is found among the others`() {
        val found = list(
            FakeWeb.entry("v9.0.0", file), // the Windows program
            FakeWeb.entry("android-v0.1.9", file),
            FakeWeb.entry("android-v0.1.10", file),
            FakeWeb.entry("android-v0.3.0", file, draft = true),
            FakeWeb.entry("android-v0.4.0", file, sum = "short"),
            FakeWeb.entry("android-vnext", file),
        ).newest()!!
        assertEquals("0.1.10", found.version)
        assertEquals(FakeWeb.address("0.1.10"), found.url)
    }

    @Test fun `no release and no answer are different things`() {
        assertNull(list().newest())
        assertEquals(Text.UPDATE_UNREACHABLE, problem { Updates(FakeWeb(emptyMap())).newest() })
    }

    @Test fun `a complete file is saved`() {
        val updates = Updates(FakeWeb.offering("0.2.0", file))
        val target = File(folder.root, "app")
        updates.download(updates.newest()!!, target)
        assertArrayEquals(file, target.readBytes())
    }

    @Test fun `a changed or longer file is not saved`() {
        val target = File(folder.root, "app")
        val changed = Updates(FakeWeb.offering("0.2.0", file, sum = "0".repeat(64)))
        assertEquals(Text.UPDATE_DAMAGED, problem { changed.download(changed.newest()!!, target) })
        val longer = Updates(FakeWeb.offering("0.2.0", file))
        val short = Release("0.2.0", FakeWeb.address("0.2.0"), 3, sha256(file))
        assertEquals(Text.UPDATE_UNREACHABLE, problem { longer.download(short, target) })
        assertFalse(target.exists())
    }
}
