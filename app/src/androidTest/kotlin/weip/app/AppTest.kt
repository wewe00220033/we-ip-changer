package weip.app

import android.app.AlertDialog
import android.content.Intent
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.ParcelFileDescriptor
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import weip.AppError
import weip.FakeRouter
import weip.Login
import weip.Net
import weip.PublicIp
import weip.PublicLookup
import weip.Text

/** The whole app on a real Android system, against a pretend router inside the same phone. The
 * encryption of the connection and of the password is Android's own. */
@RunWith(AndroidJUnit4::class)
class AppTest {
    private val tests = InstrumentationRegistry.getInstrumentation()
    private val context = tests.targetContext
    private val router = FakeRouter()
    private val vault = Vault(context)
    private val realConnect = Work.connect

    @Before fun prepare() {
        vault.forget()
        router.ip = "203.0.113.10" // an address reserved for examples
        router.nextIps += "203.0.113.77"
        Work.connect = { Line({ it.openConnection() as HttpURLConnection }, { PublicIp(router.ip, true) }) }
        shell("mkdir -p /sdcard/weip")
        onScreen { Work.clear() }
    }

    @After fun close() {
        if (onScreen { Work.busy }) onScreen { Work.stop() }
        waitForWork()
        Work.connect = realConnect
        vault.forget()
        router.close()
    }

    // --- helpers -----------------------------------------------------------------------

    private fun shell(command: String): String {
        val out = tests.uiAutomation.executeShellCommand(command)
        return ParcelFileDescriptor.AutoCloseInputStream(out).use { it.readBytes() }.toString(Charsets.UTF_8)
    }

    private fun picture(name: String) {
        Thread.sleep(700) // let the drawing finish
        shell("screencap -p /sdcard/weip/$name.png")
    }

    private fun open(language: String): MainActivity {
        Settings(context).language = language
        val intent = Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        return tests.startActivitySync(intent) as MainActivity
    }

    private fun <T> onScreen(action: () -> T): T {
        var found: T? = null
        tests.runOnMainSync { found = action() }
        tests.waitForIdleSync()
        @Suppress("UNCHECKED_CAST")
        return found as T
    }

    private fun MainActivity.press(id: Int) {
        val pressed = onScreen { findViewById<View>(id).let { it.isEnabled && it.isShown && it.performClick() } }
        assertTrue(resources.getResourceEntryName(id), pressed)
    }

    private fun MainActivity.read(id: Int) = onScreen { findViewById<TextView>(id).text.toString() }

    /** A press from code also works on a button that nobody could see or read. */
    private fun MainActivity.checkButtons() = onScreen {
        val density = resources.displayMetrics.density
        for (id in listOf(R.id.change, R.id.stop, R.id.check, R.id.link, R.id.settings, R.id.history, R.id.reboot)) {
            val button = findViewById<Button>(id)
            if (button.visibility != View.VISIBLE) continue
            val name = resources.getResourceEntryName(id)
            assertTrue("$name is ${button.width}x${button.height}", button.height >= 48 * density && button.width >= 48 * density)
            val needed = button.layout.height + button.compoundPaddingTop + button.compoundPaddingBottom
            assertTrue("the text of $name is cut", needed <= button.height)
        }
    }

    private fun waitForWork() {
        val end = System.currentTimeMillis() + 60_000
        while (onScreen { Work.busy }) {
            assertTrue("the job is stuck", System.currentTimeMillis() < end)
            Thread.sleep(100)
        }
    }

    private fun MainActivity.link(password: String = FakeRouter.PASSWORD) {
        press(R.id.link)
        onScreen {
            dialog!!.findViewById<EditText>(R.id.host).setText(router.host)
            dialog!!.findViewById<EditText>(R.id.password).setText(password)
            dialog!!.getButton(AlertDialog.BUTTON_POSITIVE).performClick()
        }
        waitForWork()
        val expected = if (password == FakeRouter.PASSWORD) R.string.setup_done else R.string.login_wrong
        assertEquals("router: ${router.problems}", getString(expected), read(R.id.headline))
    }

    // --- the app -----------------------------------------------------------------------

    private fun tour(language: String) {
        val app = open(language)
        assertFalse(onScreen { app.findViewById<View>(R.id.change).isEnabled })
        app.checkButtons()
        picture("$language-1-start")
        app.press(R.id.link)
        picture("$language-2-link")
        app.link()
        assertEquals(app.getString(R.string.linked), app.read(R.id.badge))
        app.press(R.id.check)
        waitForWork()
        assertEquals("203.0.113.10", app.read(R.id.ip))
        picture("$language-3-checked")
        app.press(R.id.change)
        Thread.sleep(1500)
        assertTrue(onScreen { app.findViewById<View>(R.id.stop).isShown })
        app.checkButtons()
        picture("$language-4-changing")
        waitForWork()
        assertEquals("203.0.113.77", app.read(R.id.ip))
        picture("$language-5-changed")
        app.press(R.id.settings)
        picture("$language-6-settings")
        app.press(R.id.history)
        picture("$language-7-history")
        assertEquals("203.0.113.77", History(context).read().first().after)
        assertNull("logged out", router.session)
        assertEquals(1, router.resets)
        assertEquals(0, router.count(FakeRouter.REBOOT))
        onScreen { app.finish() }
    }

    @Test fun arabic() = tour("ar")

    @Test fun english() = tour("en")

    @Test fun biggestText() {
        val settings = Settings(context)
        settings.textSize = Settings.TEXT_SIZES.last()
        try {
            val app = open("ar")
            app.checkButtons()
            picture("ar-8-biggest")
            app.press(R.id.link)
            picture("ar-9-biggest-link")
            onScreen { app.finish() }
        } finally {
            settings.textSize = 100
        }
    }

    @Test fun wrongPasswordIsTriedOnce() {
        val app = open("en")
        app.link("wrong")
        assertEquals(1, router.failures)
        assertFalse(vault.linked)
        onScreen { app.finish() }
    }

    @Test fun stopEndsTheChange() {
        router.pollsWhenDown = 1000
        val app = open("en")
        app.link()
        app.press(R.id.change)
        Thread.sleep(2000)
        assertTrue("${app.read(R.id.headline)} ${router.problems}", onScreen { Work.stoppable })
        app.press(R.id.stop)
        waitForWork()
        assertEquals(app.getString(R.string.cancelled), app.read(R.id.headline))
        assertNull(router.session)
        onScreen { app.finish() }
    }

    @Test fun changeGoesOnBehindAnotherApp() {
        router.pollsWhenDown = 5
        val app = open("en")
        app.link()
        app.press(R.id.change)
        Thread.sleep(1500)
        shell("input keyevent KEYCODE_HOME")
        Thread.sleep(1500)
        assertTrue(onScreen { Work.busy })
        // This is what keeps Android from freezing the app or cutting its network.
        assertTrue("isForeground=true" in shell("dumpsys activity services ${context.packageName}"))
        waitForWork()
        assertEquals("203.0.113.77", onScreen { Work.result!!.ip })
        assertNull(router.session)
        assertFalse("isForeground=true" in shell("dumpsys activity services ${context.packageName}"))
        onScreen { app.finish() }
    }

    @Test fun restartNeedsAnAnswer() {
        val app = open("en")
        app.link()
        app.press(R.id.reboot)
        assertEquals(0, router.count(FakeRouter.REBOOT))
        onScreen { app.dialog!!.getButton(AlertDialog.BUTTON_POSITIVE).performClick() }
        waitForWork()
        assertEquals(1, router.count(FakeRouter.REBOOT))
        onScreen { app.finish() }
    }

    // --- the password ------------------------------------------------------------------

    private val secret = "sécret-ش-1"

    private fun files() = context.dataDir.walk().filter { it.isFile }.toList()

    @Test fun passwordIsOnlyKeptEncrypted() {
        vault.save(Login("192.168.1.1", "admin", secret, "ab"))
        assertEquals(secret, Vault(context).load()!!.password)
        for (file in files()) {
            assertFalse(file.name, String(file.readBytes(), Charsets.UTF_8).contains("cret-"))
        }
        vault.forget()
        assertNull(vault.load())
    }

    @Test fun damagedOrMovedFileIsRefused() {
        val file = File(context.filesDir, "login.bin")
        vault.save(Login("192.168.1.1", "admin", secret, "ab"))
        val good = file.readBytes()
        file.writeBytes(good.also { it[it.size - 1] = (it[it.size - 1] + 1).toByte() })
        assertEquals(Text.SAVED_UNREADABLE, assertThrows(AppError::class.java) { vault.load() }.problem.text)
        vault.save(Login("192.168.1.1", "admin", secret, "ab")) // makes a new key
        file.writeBytes(good)
        assertEquals(Text.SAVED_UNREADABLE, assertThrows(AppError::class.java) { vault.load() }.problem.text)
    }

    // --- the real network --------------------------------------------------------------

    /** Has Android test its Wi-Fi again, with its own code and not the app's. */
    @Suppress("DEPRECATION")
    private fun androidsOwnCheck(): String {
        val manager = context.getSystemService(ConnectivityManager::class.java)
        fun wifi() = manager.allNetworks.firstOrNull {
            manager.getNetworkCapabilities(it)?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true
        }
        wifi()?.let { manager.reportNetworkConnectivity(it, false) }
        Thread.sleep(20_000)
        val now = wifi() ?: return "no Wi-Fi, works=false"
        val works = manager.getNetworkCapabilities(now)?.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
        return "name servers=${manager.getLinkProperties(now)?.dnsServers?.size} default=${manager.activeNetwork == now} works=$works"
    }

    private fun answer(net: Net, url: String) = try {
        net.open(URL(url)).run {
            connectTimeout = 10_000
            readTimeout = 10_000
            inputStream.use { it.readBytes() }
        }
        "ok"
    } catch (e: Exception) {
        generateSequence<Throwable>(e) { it.cause }.joinToString(" < ") { "${it.javaClass.simpleName}: ${it.message}" }
    }

    @Test fun publicAddressIsFoundOverWifi() {
        val wifi = try {
            WifiNet(context)
        } catch (e: AppError) {
            null
        }
        assumeTrue("no Wi-Fi on this system", wifi != null)
        wifi!!.use { tied ->
            val tries = (1..4).map { number ->
                if (number > 1) Thread.sleep(8_000)
                if (PublicLookup(fetch = PublicLookup.fetcher(tied)).ask().ip != null) return
                "with a name: ${answer(tied, PublicLookup.SOURCES.first())}, without: ${answer(tied, "https://1.1.1.1/cdn-cgi/trace")}"
            }
            // The emulator's Wi-Fi is sometimes broken. Android's own check of it decides whose fault this is.
            val android = androidsOwnCheck()
            assumeTrue("Wi-Fi is broken here: $android $tries", "works=true" in android)
            fail("Wi-Fi works, but not for the app: $android $tries")
        }
    }
}
