package weip.app

import android.app.Activity
import android.app.AlertDialog
import android.app.Application
import android.app.Instrumentation
import android.app.NotificationManager
import android.content.ClipboardManager
import android.content.ComponentName
import android.content.Intent
import android.content.IntentFilter
import android.net.ConnectivityManager
import android.content.pm.PackageManager
import android.graphics.Rect
import android.net.NetworkCapabilities
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.ParcelFileDescriptor
import android.os.SystemClock
import android.view.MotionEvent
import android.view.View
import android.view.ContextThemeWrapper
import android.view.ViewGroup
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.TextView
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.KeyStore
import javax.crypto.Cipher
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.Timeout
import org.junit.runner.RunWith
import java.time.LocalDateTime
import java.util.Base64
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import weip.Agenda
import weip.AppError
import weip.Book
import weip.FakeRouter
import weip.FakeWeb
import weip.Handover
import weip.Login
import weip.NEXT_COUNT
import weip.Net
import weip.Outcome
import weip.Plan
import weip.PlanKind
import weip.PlanNews
import weip.PrayerBook
import weip.PrayerPlan
import weip.Place
import weip.Sky
import weip.Slot
import weip.Who
import weip.City
import weip.Mark
import weip.Presence
import weip.PublicIp
import weip.PublicLookup
import weip.ROUTERS
import weip.Sight
import weip.Sighting
import weip.Text
import weip.Try
import weip.Usage
import weip.WifiOpen
import weip.edit
import weip.lastingText
import weip.signalText
import weip.toJson

/** The whole app on a real Android system, against a pretend router inside the same phone. The
 * encryption of the connection and of the password is Android's own. */
@RunWith(AndroidJUnit4::class)
class AppTest {
    private val tests = InstrumentationRegistry.getInstrumentation()
    private val context = tests.targetContext
    @get:Rule val limit: Timeout = Timeout.seconds(180) // a test that waits for ever tells nothing

    private val router = FakeRouter()
    private val vault = Vault(context)
    private val realConnect = Work.connect

    @Before fun prepare() {
        Work.nextCount = 3600 // no test should wait for it by accident
        vault.forget()
        router.ip = "203.0.113.10" // an address reserved for examples
        router.nextIps += "203.0.113.77"
        Work.connect = { Line({ it.openConnection() as HttpURLConnection }, { PublicIp(router.ip, true) }, FakeRouter.PHONE_IP, dns = { true }) }
        shell("mkdir -p /sdcard/weip")
        if (Build.VERSION.SDK_INT >= 33) shell("pm grant ${context.packageName} android.permission.POST_NOTIFICATIONS")
        Settings(context).run { askedNotices = true; askChange = true; historyDays = 0; found(null); devicesShown = null; live = false; liveSeconds = 15; look = Theme.NAVY } // so nothing looks for updates by itself
        History(context).clear()
        Shelf(context).save(Book())
        Shelf(context).noteWifiOpen(WifiOpen(emptyList()))
        PlanAlarm.ring = true
        PlanShelf(context).save(Agenda())
        PrayerShelf(context).save(PrayerBook())
        Settings(context).run { computer = null; share(null, null); prayerChanges = 0 }
        context.getSystemService(NotificationManager::class.java).cancelAll()
        onScreen { Work.clear() }
    }

    @After fun close() {
        PlanShelf(context).save(Agenda()) // or an alarm would come in the middle of another test
        PrayerShelf(context).save(PrayerBook())
        if (onScreen { Work.busy }) onScreen { Work.stop() }
        waitForWork()
        Work.connect = realConnect
        Work.nextCount = NEXT_COUNT
        for (name in listOf("traffic.json", "presence.json")) File(context.filesDir, name).delete()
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

    private fun Screen.press(id: Int) {
        val pressed = onScreen { findViewById<View>(id).let { it.isEnabled && it.isShown && it.performClick() } }
        assertTrue(resources.getResourceEntryName(id), pressed)
    }

    private fun Screen.read(id: Int) = onScreen { findViewById<TextView>(id).text.toString() }

    /** A press from code also works on a button that nobody could see or read. */
    private fun MainActivity.checkButtons() = onScreen {
        for (id in listOf(
            R.id.update, R.id.copy, R.id.change, R.id.stop, R.id.check, R.id.devices, R.id.link, R.id.settings, R.id.history, R.id.reboot,
            R.id.copy_lines, R.id.report,
        )) {
            val button = findViewById<Button>(id)
            if (button.visibility != View.VISIBLE) continue
            check(button)
        }
    }

    private fun check(button: Button) {
        val density = button.resources.displayMetrics.density
        assertTrue("${button.text} is ${button.width}x${button.height}", button.height >= 48 * density && button.width >= 48 * density)
        val needed = button.layout.height + button.compoundPaddingTop + button.compoundPaddingBottom
        assertTrue("${button.text} is cut", needed <= button.height)
    }

    /** The buttons of the open question: its colour, and whether both can be read and touched. */
    private fun Screen.checkQuestion(colour: Int) = onScreen {
        val (yes, no) = listOf(R.id.yes, R.id.no).map { dialog!!.findViewById<Button>(it) }
        for (button in listOf(yes, no)) {
            check(button)
            val seen = Rect()
            assertTrue(button.getGlobalVisibleRect(seen))
            assertEquals("${button.text} is cut", listOf(button.width, button.height), listOf(seen.width(), seen.height()))
        }
        assertEquals(getColor(colour), yes.backgroundTintList!!.defaultColor)
        assertEquals(getColor(R.color.plain), no.backgroundTintList!!.defaultColor)
        assertEquals(getString(R.string.cancel), no.text.toString())
    }

    private fun Screen.answer(id: Int) {
        val box = onScreen { dialog!! }
        assertTrue(onScreen { box.isShowing && box.findViewById<View>(id).performClick() })
        assertFalse(onScreen { box.isShowing })
    }

    /** Keeps a finger on the red button. */
    private fun Screen.hold(millis: Long = Screen.HOLD_MS + 700) {
        val box = onScreen { dialog!! }
        val button = onScreen { box.findViewById<Button>(R.id.yes) }
        fun touch(action: Int) = onScreen {
            val now = SystemClock.uptimeMillis()
            val event = MotionEvent.obtain(now, now, action, button.width / 2f, button.height / 2f, 0)
            button.dispatchTouchEvent(event)
            event.recycle()
        }
        touch(MotionEvent.ACTION_DOWN)
        Thread.sleep(millis)
        touch(MotionEvent.ACTION_UP)
        assertEquals(millis < Screen.HOLD_MS, onScreen { box.isShowing })
    }

    private fun MainActivity.pressBelow(button: Int) {
        assertTrue(onScreen { dialog!!.isShowing && dialog!!.getButton(button).performClick() })
    }

    private fun MainActivity.agreeToChange() {
        press(R.id.change)
        answer(R.id.yes)
    }

    private fun copied(): String {
        val end = System.currentTimeMillis() + 5_000 // Android only shows it to the window in front
        while (true) {
            val clip = onScreen { context.getSystemService(ClipboardManager::class.java).primaryClip }
            if (clip != null) return clip.getItemAt(0).text.toString()
            assertTrue("nothing was copied", System.currentTimeMillis() < end)
            Thread.sleep(200)
        }
    }

    /** Presses the line of the open list that has this text. */
    private fun MainActivity.pressLine(line: String) = onScreen {
        val list = dialog!!.listView
        val place = (0 until list.count).first { list.getItemAtPosition(it).toString() == line }
        list.performItemClick(list, place, place.toLong())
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
        app.checkButtons()
        picture("$language-3-checked")
        app.press(R.id.change)
        app.checkQuestion(R.color.main)
        picture("$language-ask")
        app.answer(R.id.yes)
        Thread.sleep(1500)
        assertTrue(onScreen { app.findViewById<View>(R.id.stop).isShown })
        app.checkButtons()
        picture("$language-4-changing")
        waitForWork()
        assertEquals("203.0.113.77", app.read(R.id.ip))
        picture("$language-5-changed")
        app.press(R.id.settings)
        picture("$language-6-settings")
        assertEquals("203.0.113.77", History(context).read().first().after)
        app.press(R.id.settings)
        app.pressLine(app.getString(R.string.about))
        picture("$language-about")
        assertNull("logged out", router.session)
        assertEquals(1, router.resets)
        assertEquals(0, router.count(FakeRouter.REBOOT))
        onScreen { app.finish() }
    }

    @Test fun arabic() = tour("ar")

    @Test fun english() = tour("en")

    private fun textOf(size: Int, name: String) {
        val settings = Settings(context)
        settings.textSize = size
        try {
            val app = open("ar")
            app.checkButtons()
            picture(name)
            app.press(R.id.link)
            picture("$name-link")
            app.link()
            app.press(R.id.check)
            waitForWork()
            app.checkButtons()
            app.press(R.id.reboot)
            app.checkQuestion(R.color.stop)
            picture("$name-ask")
            onScreen { app.finish() }
        } finally {
            settings.textSize = 100
        }
    }

    @Test fun biggestText() = textOf(Settings.TEXT_SIZES.last(), "ar-8-biggest")

    @Test fun smallestText() = textOf(Settings.TEXT_SIZES.first(), "ar-9-smallest")

    @Test fun changeNeedsAnAnswerUnlessTurnedOff() {
        val app = open("en")
        app.link()
        app.press(R.id.change)
        app.answer(R.id.no)
        assertFalse(onScreen { Work.busy })
        assertEquals(0, router.resets)
        app.press(R.id.settings)
        app.pressLine(app.getString(R.string.ask_first, app.getString(R.string.yes)))
        assertFalse(Settings(context).askChange)
        onScreen { app.dialog!!.dismiss() }
        app.press(R.id.change)
        waitForWork()
        assertEquals(1, router.resets)
        onScreen { app.finish() }
    }

    /** One for each pause, and one more. */
    @Test fun fourAttemptsUnlessChosen() {
        context.getSharedPreferences("settings", 0).edit().remove("attempts").commit()
        assertEquals(4, Settings(context).attempts)
        Settings(context).attempts = 10
        assertEquals(10, Settings(context).attempts)
        context.getSharedPreferences("settings", 0).edit().remove("attempts").commit()
    }

    @Test fun stepsHistoryAndLinkAreCopied() {
        val app = open("en")
        app.link()
        app.agreeToChange()
        assertFalse(onScreen { app.findViewById<View>(R.id.copy_lines).isShown })
        waitForWork()
        app.press(R.id.copy_lines)
        val steps = copied()
        assertTrue(steps, BuildConfig.VERSION_NAME in steps && "[IP-1]" in steps && "[IP-2]" in steps)
        for (private in listOf(FakeRouter.PASSWORD, "203.0.113")) assertFalse(steps, private in steps)
        app.press(R.id.history)
        app.choose(R.string.copy_history)
        assertTrue(copied(), "[IP-1] → [IP-2]" in copied())
        app.press(R.id.settings)
        app.pressLine(app.getString(R.string.about))
        app.pressBelow(AlertDialog.BUTTON_NEUTRAL)
        assertEquals("https://github.com/wewe00220033/we-ip-changer/tree/android", copied())
        onScreen { app.finish() }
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
        app.agreeToChange()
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
        app.agreeToChange()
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
        val shown = context.getSystemService(NotificationManager::class.java).activeNotifications
        assertTrue("the result is told", shown.any { it.id == Notices.RESULT })
        onScreen { app.finish() }
    }

    @Test fun restartNeedsAnAnswer() {
        val app = open("en")
        app.link()
        app.press(R.id.reboot)
        assertEquals(0, router.count(FakeRouter.REBOOT))
        onScreen { app.dialog!!.findViewById<View>(R.id.yes).performClick() }
        app.hold(500)
        assertFalse("a short tap does nothing", onScreen { Work.busy })
        app.hold()
        waitForWork()
        assertEquals(1, router.count(FakeRouter.REBOOT))
        assertEquals(app.getString(R.string.reboot_done), app.read(R.id.headline))
        onScreen { app.finish() }
    }

    @Test fun screenOpenedAgainQuicklyStillGetsNews() {
        val order = mutableListOf<String>()
        val watcher = object : Application.ActivityLifecycleCallbacks {
            override fun onActivityStarted(activity: Activity) { order += "new starts" }
            override fun onActivityStopped(activity: Activity) { order += "old stops" }
            override fun onActivityCreated(activity: Activity, state: Bundle?) = Unit
            override fun onActivityResumed(activity: Activity) = Unit
            override fun onActivityPaused(activity: Activity) = Unit
            override fun onActivitySaveInstanceState(activity: Activity, state: Bundle) = Unit
            override fun onActivityDestroyed(activity: Activity) = Unit
        }
        val application = context.applicationContext as Application
        var app = open("en")
        application.registerActivityLifecycleCallbacks(watcher)
        try {
            for (time in 1..5) {
                onScreen { order.clear(); app.finish() }
                app = open("en")
                val end = System.currentTimeMillis() + 15_000
                while (onScreen { order.size } < 2 && System.currentTimeMillis() < end) Thread.sleep(100)
                assertTrue("$order", onScreen { Work.onChange != null })
                if (onScreen { order.toList() } == listOf("new starts", "old stops")) return
            }
            assumeTrue("the old screen never stopped last: $order", false)
        } finally {
            application.unregisterActivityLifecycleCallbacks(watcher)
            onScreen { app.finish() }
        }
    }

    @Test fun addressIsCopied() {
        val app = open("en")
        assertFalse(onScreen { app.findViewById<View>(R.id.copy).isShown })
        app.link()
        app.press(R.id.check)
        waitForWork()
        app.press(R.id.copy)
        assertEquals("203.0.113.10", copied())
        onScreen { app.finish() }
    }

    @Test fun historyIsClearedAfterAnAnswer() {
        val app = open("en")
        app.link()
        app.agreeToChange()
        waitForWork()
        app.press(R.id.history)
        app.choose(R.string.clear_history)
        assertEquals(1, History(context).read().size)
        app.hold()
        assertTrue(History(context).read().isEmpty())
        onScreen { app.finish() }
    }

    @Test fun quickSettingsButtonChangesTheAddress() {
        open("en").run { link(); onScreen { finish() } }
        shell("input keyevent KEYCODE_HOME")
        val opened = tests.addMonitor(MainActivity::class.java.name, null, false)
        val tile = ComponentName(context, ChangeTile::class.java).flattenToString()
        try {
            shell("cmd statusbar add-tile $tile")
            Thread.sleep(3_000)
            shell("cmd statusbar expand-settings")
            Thread.sleep(3_000)
            picture("en-8-tile")
            shell("cmd statusbar click-tile $tile")
            val app = opened.waitForActivityWithTimeout(15_000)
            assertTrue("the button did not open the app", app != null)
            Thread.sleep(1_000)
            assertEquals("a tap by mistake changes nothing", 0, router.resets)
            (app as MainActivity).answer(R.id.yes)
            waitForWork()
            onScreen { app.finish() } // or the next test would find it open and wait for ever
            assertEquals(1, router.resets)
            assertEquals("203.0.113.77", onScreen { Work.result!!.ip })
            assertNull(router.session)
        } finally {
            tests.removeMonitor(opened)
            shell("cmd statusbar remove-tile $tile")
            shell("cmd statusbar collapse")
        }
        shell("input keyevent KEYCODE_HOME")
    }

    // --- waiting, the quick check, reports and the history ---------------------------------

    private fun sameAddress(language: String) {
        router.nextIps.clear()
        val app = open(language)
        app.link()
        app.agreeToChange()
        waitFor(30) { onScreen { Work.waiting ?: 0 } in 1..27 }
        assertNull("the router's page is free meanwhile", router.session)
        assertTrue(app.read(R.id.headline), "0:" in app.read(R.id.headline))
        app.checkButtons()
        picture("$language-11-waiting")
        app.press(R.id.stop)
        waitForWork()
        assertEquals(app.words(weip.Message(Text.RESULT_SAME, "203.0.113.10")), app.read(R.id.headline))
        assertEquals(1, router.resets)
        picture("$language-12-same")
        val event = History(context).read().single()
        assertEquals(listOf(Try.SAME) to false, event.tries to event.changed)
        router.nextIps += "203.0.113.77"
        app.agreeToChange()
        waitForWork()
        app.press(R.id.history)
        picture("$language-7-history")
        app.choose(app.getString(R.string.period, app.getString(R.string.period_all)))
        picture("$language-13-periods")
        app.choose(R.string.period_today)
        assertTrue(onScreen { "203.0.113.77" in app.dialog!!.findViewById<TextView>(R.id.events).text })
        app.choose(R.string.close)
        app.press(R.id.report)
        picture("$language-14-report")
        app.choose(R.string.copy_text)
        assertTrue(copied(), copied().startsWith(app.getString(R.string.report_question)) && "[IP-1]" in copied())
        assertFalse(copied(), "203.0.113" in copied())
        onScreen { app.finish() }
    }

    @Test fun sameAddressInArabic() = sameAddress("ar")

    @Test fun sameAddressInEnglish() = sameAddress("en")

    /** Stands in for the other app that would open. */
    private fun instead(filter: IntentFilter, answer: Instrumentation.ActivityResult?, test: () -> Unit) {
        val other = tests.addMonitor(filter, answer, true)
        try {
            test()
            waitFor { other.hits == 1 }
        } finally {
            tests.removeMonitor(other)
        }
    }

    @Test fun reportsAndTablesLeaveTheAppOnlyThroughAndroid() {
        val app = open("en")
        app.link()
        app.agreeToChange()
        waitForWork()
        app.press(R.id.report)
        instead(IntentFilter(Intent.ACTION_VIEW).apply { addDataScheme("https") }, null) { app.choose(R.string.open_github) }
        val file = File(context.cacheDir, "history.csv")
        val answer = Instrumentation.ActivityResult(Activity.RESULT_OK, Intent().setData(Uri.fromFile(file)))
        val asked = IntentFilter(Intent.ACTION_CREATE_DOCUMENT).apply { addCategory(Intent.CATEGORY_OPENABLE); addDataType("text/csv") }
        app.press(R.id.history)
        instead(asked, answer) { app.choose(R.string.save_csv) }
        waitFor { file.exists() && file.length() > 0 }
        val rows = file.readText().lines()
        assertTrue("$rows", rows.size == 3 && rows[1].endsWith(",Changed,203.0.113.10,203.0.113.77,1,changed,changed"))
        file.delete()
        onScreen { app.finish() }
    }

    @Test fun theHistoryIsKeptAsLongAsChosen() {
        val file = File(context.filesDir, "history.txt")
        val old = "2020-01-01 10:00\tfalse\t203.0.113.10\t?" // as an older version wrote it
        val run = Outcome("203.0.113.10", "203.0.113.77", listOf(Try.CHANGED))
        file.writeText(old)
        History(context).add(run)
        assertEquals(listOf(true, false), History(context).read().map { it.changed })
        Settings(context).historyDays = 30
        History(context).add(run)
        assertEquals(listOf(true, true), History(context).read().map { it.changed })
    }

    @Test fun quickCheckSaysWhatIsWrong() {
        val real = Work.connect
        Work.connect = { Line({ throw java.io.IOException("nobody") }, { PublicIp(null, false) }) }
        val app = open("ar")
        app.press(R.id.check) // also before a router is linked
        waitForWork()
        assertEquals(app.getString(R.string.health_nothing), app.read(R.id.headline))
        Work.connect = real
        app.link()
        Work.connect = { real(it).let { line -> Line(line.net, { PublicIp(null, false) }, line.own) } }
        app.press(R.id.check)
        waitForWork()
        assertEquals(app.getString(R.string.health_no_internet), app.read(R.id.headline))
        picture("ar-15-no-internet")
        router.rules += mapOf(
            "ID" to "InternetGatewayDevice.X_TimeRule.9.", "RuleName" to "weip-home-open", "Enable" to 1, "TimeMode" to "0",
            "DailyFrom" to "04:00", "DailyTo" to "04:01", "Devices" to listOf(mapOf("MACAddress" to FakeRouter.PHONE)),
        )
        app.press(R.id.check)
        waitForWork()
        assertEquals(app.getString(R.string.health_cut), app.read(R.id.headline))
        assertNull(router.session)
        onScreen { app.finish() }
    }

    @Test fun anotherRouterAddressIsOfferedAndNotUsedByItself() {
        val real = Work.connect
        Work.connect = { app ->
            real(app).let { line ->
                Line({ url -> if (url.host == "192.168.1.1") throw java.io.IOException("nobody") else line.net.open(url) }, line.lookup, line.own, router.host)
            }
        }
        val app = open("ar")
        app.press(R.id.link)
        fun <T : View> field(id: Int) = app.dialog!!.findViewById<T>(id)
        waitFor(20) { onScreen { field<View>(R.id.use_address).isShown } }
        assertEquals("192.168.1.1", onScreen { field<EditText>(R.id.host).text.toString() })
        assertEquals(0, router.count(FakeRouter.LOGIN))
        picture("ar-16-elsewhere")
        onScreen { check(field<Button>(R.id.use_address)); field<View>(R.id.use_address).performClick() }
        assertEquals(router.host, onScreen { field<EditText>(R.id.host).text.toString() })
        onScreen {
            field<EditText>(R.id.password).setText(FakeRouter.PASSWORD)
            app.dialog!!.getButton(AlertDialog.BUTTON_POSITIVE).performClick()
        }
        waitForWork()
        assertEquals(router.host, vault.load()!!.host)
        onScreen { app.finish() }
    }

    @Test fun aNewDeviceIsToldUntilTheUserHasSeenIt() {
        atHome("ar") {
            assertFalse(onScreen { findViewById<View>(R.id.know_them).isShown })
            router.hosts += FakeRouter.Host(FakeRouter.STRANGER, "Visitor-Phone", "192.168.1.60")
            press(R.id.refresh)
            waitForWork()
            assertEquals(getString(R.string.strangers, isolated("Visitor-Phone")), read(R.id.notes))
            picture("ar-d28-new")
            onScreen { Shelf(context).edit { it.rename(listOf(FakeRouter.KID), "Kid") } }
            router.hosts += FakeRouter.Host("00:00:5E:00:53:78", "Kid-Phone-Wireless", "192.168.1.61")
            press(R.id.refresh)
            waitForWork()
            val hint = getString(R.string.perhaps_known, isolated("Kid-Phone-Wireless"), isolated("Kid"))
            assertTrue(hint in read(R.id.notes))
            picture("ar-d29-hint")
        }
        val main = open("ar")
        assertEquals(main.getString(R.string.devices_new, isolated("2")), main.read(R.id.devices))
        onScreen { main.finish() }
        atHome("ar") {
            press(R.id.know_them)
            assertFalse(onScreen { findViewById<View>(R.id.know_them).isShown || findViewById<View>(R.id.notes).isShown })
        }
        assertTrue(Shelf(context).load().fresh.isEmpty())
        assertTrue("nothing is done about it", router.rules.isEmpty())
    }

    /** Opens a link the way browsers do: any app that says it can may answer. */
    private fun follow(link: String): MainActivity {
        val screen = tests.addMonitor(MainActivity::class.java.name, null, false)
        val intent = Intent.parseUri(link, Intent.URI_INTENT_SCHEME).addCategory(Intent.CATEGORY_BROWSABLE).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        assertNull(intent.component)
        assertEquals(context.packageName, context.packageManager.resolveActivity(intent, 0)?.activityInfo?.packageName)
        context.startActivity(intent)
        return (tests.waitForMonitorWithTimeout(screen, 20_000) as MainActivity).also { tests.waitForIdleSync() }
    }

    private fun Screen.asked() = onScreen { dialog!!.findViewById<TextView>(R.id.note).text.toString() }

    @Test fun namesComeFromTheComputerAfterAYes() {
        val shelf = Shelf(context)
        Settings(context).language = "ar"
        onScreen { shelf.save(Book(mapOf(FakeRouter.PHONE to "Phone", FakeRouter.STRANGER to "Aunt"), setOf(FakeRouter.STRANGER))) }
        val before = shelf.load()
        val app = follow(FakeRouter.HANDOVER_LINK)
        for (words in listOf("أحمد", "التليفزيون", "Phone", app.getString(R.string.handover_unnamed, isolated(FakeRouter.PC)), app.getString(R.string.handover_note))) assertTrue(words, words in app.asked())
        picture("ar-17-handover")
        app.choose(R.string.cancel)
        assertEquals("only after a yes", before, shelf.load())
        onScreen { app.finish() }

        val again = follow(FakeRouter.HANDOVER_LINK)
        again.choose(R.string.save)
        assertEquals(again.getString(R.string.handover_done), again.asked())
        val book = shelf.load()
        assertEquals(setOf(FakeRouter.STRANGER, FakeRouter.PC, FakeRouter.PHONE), book.guarded)
        assertEquals("Aunt", book.names[FakeRouter.STRANGER])
        assertEquals("أحمد", book.names[FakeRouter.PHONE])
        again.choose(R.string.close)
        // The app is open now, so the same link comes in another way.
        onScreen { again.startActivity(Intent.parseUri(FakeRouter.HANDOVER_LINK, Intent.URI_INTENT_SCHEME)) }
        waitFor { onScreen { again.dialog?.isShowing == true } }
        assertEquals(again.getString(R.string.handover_same), again.asked())
        again.choose(R.string.close)
        val turned = tests.addMonitor(MainActivity::class.java.name, null, false)
        onScreen { again.recreate() }
        val last = tests.waitForMonitorWithTimeout(turned, 20_000) as MainActivity
        assertTrue("asked once, not again after the phone is turned", onScreen { last.dialog == null })
        onScreen { last.finish() }
        assertEquals(book, shelf.load())
        assertEquals("the router is not asked for this", 0, router.count(FakeRouter.LOGIN))
    }

    @Test fun aBrokenLinkChangesNothing() {
        Settings(context).language = "en"
        for (link in listOf("intent://names", "intent://names?book=x", "intent://names?book=")) {
            val app = follow("$link#Intent;scheme=weip;package=${context.packageName};end")
            assertEquals(app.getString(R.string.handover_damaged), app.asked())
            onScreen { app.finish() }
        }
        // Another app can send anything to a screen that browsers may open.
        val odd = Intent(context, MainActivity::class.java).setData(Uri.parse("mailto:x")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        val app = tests.startActivitySync(odd) as MainActivity
        assertEquals(app.getString(R.string.handover_damaged), app.asked())
        onScreen { app.finish() }
        assertEquals(Book(), Shelf(context).load())
    }

    // --- the devices at home -------------------------------------------------------------

    /** The list of devices, opened from the main screen. */
    private fun atHome(language: String = "en", test: DevicesActivity.() -> Unit) {
        val main = open(language)
        main.link()
        val opened = tests.addMonitor(DevicesActivity::class.java.name, null, false)
        main.press(R.id.devices)
        val app = opened.waitForActivityWithTimeout(15_000) as DevicesActivity
        tests.removeMonitor(opened)
        waitForWork()
        app.test()
        assertNull("logged out", router.session)
        onScreen { app.finish(); main.finish() }
    }

    private fun inside(view: View): List<View> =
        listOf(view) + if (view is ViewGroup) (0 until view.childCount).flatMap { inside(view.getChildAt(it)) } else emptyList()

    /** Presses a button of the open menu, after a look at all of them. */
    private fun Screen.choose(label: String) = onScreen {
        val buttons = inside(dialog!!.window!!.decorView).filterIsInstance<Button>().filter { it.isShown }
        buttons.forEach { if (it !is android.widget.CheckBox) check(it) }
        val button = buttons.firstOrNull { it.text.toString().replace(Regex("[\u2066-\u2069]"), "") == label }
        assertTrue("$label is not in ${buttons.map { it.text }}", button != null && button.performClick())
    }

    private fun Screen.choose(label: Int) = choose(getString(label))

    private fun DevicesActivity.lines() = inside(findViewById(R.id.list)).filter { it is ViewGroup && it.getChildAt(0)?.id == R.id.name }

    private fun View.said(id: Int) = findViewById<TextView>(id).text.toString()

    private fun DevicesActivity.tap(name: String) = onScreen {
        val line = lines().firstOrNull { name in it.said(R.id.name) }
        assertTrue("$name is not in ${lines().map { it.said(R.id.name) }}", line != null && line.performClick())
    }

    private fun DevicesActivity.state(name: String) = onScreen { lines().first { name in it.said(R.id.name) }.findViewById<Pills>(R.id.state).words.joinToString(" · ") }

    private fun Screen.type(field: Int, text: String) = onScreen { dialog!!.findViewById<EditText>(field).setText(text) }

    private fun Screen.agree(colour: Int, picture: String? = null, hold: Boolean = false) {
        checkQuestion(colour)
        picture?.let(::picture)
        if (hold) hold() else answer(R.id.yes)
        waitForWork()
    }

    private fun devicesTour(language: String, son: String) = atHome(language) {
        assertEquals(getString(R.string.devices_count, isolated("4"), isolated("5")), read(R.id.headline))
        tap("Kid-Phone-Ethernet")
        choose(R.string.rename)
        type(R.id.first, son)
        picture("$language-d1-rename")
        choose(R.string.save)
        waitForWork()
        fun named(mac: String) = weip.Labels.read(router.hosts.first { it.mac == mac }.label)
        assertEquals("the router got the name by itself", son, named(FakeRouter.KID_CABLE))
        tap(son)
        assertTrue(getString(R.string.name_shared) in asked())
        choose(R.string.same_person)
        picture("$language-d2-link")
        choose("Kid-Phone-Wireless")
        waitForWork()
        assertEquals(son, named(FakeRouter.KID))
        picture("$language-d3-devices")
        tap(son)
        picture("$language-d4-person")
        choose(R.string.cut)
        picture("$language-d5-which")
        choose(getString(R.string.which_all, "2"))
        picture("$language-d6-length")
        choose(R.string.length_30m)
        agree(R.color.stop, "$language-d7-ask")
        assertEquals("${read(R.id.headline)} ${router.problems}", setOf(FakeRouter.KID, FakeRouter.KID_CABLE), router.offline())
        assertEquals(emptySet<String>(), router.offline(LocalDateTime.now().plusMinutes(32)))
        tap("tv")
        choose(R.string.guest)
        choose(R.string.length_2h)
        agree(R.color.main, "$language-d8-guest")
        assertTrue(router.allows(FakeRouter.TV, LocalDateTime.now().plusMinutes(1)))
        assertFalse(router.allows(FakeRouter.TV, LocalDateTime.now().plusHours(3).withMinute(30)))
        picture("$language-d9-list")
        press(R.id.cut_others)
        choose(R.string.length_5m)
        checkQuestion(R.color.stop)
        picture("$language-d10-others")
        answer(R.id.no)
        tap("desktop")
        choose(R.string.protect)
        press(R.id.cut_others)
        choose(R.string.length_1h)
        agree(R.color.stop, hold = true)
        assertEquals(setOf(FakeRouter.TV, FakeRouter.KID, FakeRouter.KID_CABLE), router.offline())
        press(R.id.restore_all)
        waitForWork()
        assertEquals(emptySet<String>(), router.offline())
        assertEquals(getString(R.string.done_restored_all), read(R.id.headline))
    }

    @Test fun devicesInArabic() = devicesTour("ar", "ابني")

    @Test fun devicesInEnglish() = devicesTour("en", "My son")

    @Test fun devicesWithTheBiggestText() {
        Settings(context).textSize = Settings.TEXT_SIZES.last()
        router.allowed = listOf(FakeRouter.PHONE, FakeRouter.PC, FakeRouter.TV)
        try {
            atHome("ar") {
                picture("ar-d11-biggest")
                checkPills()
                bottom()
                picture("ar-d21-biggest-buttons")
                press(R.id.wifi_mode)
                choose(R.string.length_2h)
                checkQuestion(R.color.stop)
                picture("ar-d27-biggest-open")
                answer(R.id.no)
                tap("tv")
                picture("ar-d12-biggest-menu")
                choose(R.string.cut)
                picture("ar-d13-biggest-length")
                choose(R.string.length_other)
                type(R.id.second, "999")
                choose(R.string.days)
                assertTrue(onScreen { dialog!!.findViewById<EditText>(R.id.second).error != null })
                type(R.id.second, "3")
                choose(R.string.days)
                agree(R.color.stop, "ar-d14-biggest-ask")
                assertFalse(router.allows(FakeRouter.TV, LocalDateTime.now().plusDays(2)))
                assertTrue(router.allows(FakeRouter.TV, LocalDateTime.now().plusDays(4).withHour(12)))
                tap("desktop")
                choose(R.string.daily)
                picture("ar-d36-biggest-daily")
                onScreen { dialog!!.findViewById<View>(R.id.daily_result).run { parent.requestChildFocus(this, this) } }
                picture("ar-d37-biggest-days")
                choose(R.string.save)
                waitForWork()
                checkPills()
                press(R.id.guest_wifi)
                waitForWork()
                picture("ar-d38-biggest-guest")
                choose(R.string.close)
                press(R.id.home_dns)
                waitForWork()
                picture("ar-d39-biggest-dns")
                choose(R.string.close)
            }
        } finally {
            Settings(context).textSize = 100
        }
    }

    /** Every word in a frame can be read, and no frame leaves its line. */
    private fun DevicesActivity.checkPills() = onScreen {
        val all = inside(findViewById(R.id.list)).filterIsInstance<Pills>()
        assertTrue(all.sumOf { it.childCount } > 5)
        for (pills in all) for (pill in (0 until pills.childCount).map { pills.getChildAt(it) as TextView }) {
            assertTrue("${pill.text}", pill.left >= 0 && pill.right <= pills.width && pill.bottom <= pills.height)
            assertTrue("${pill.text} is cut", pill.layout.height + pill.compoundPaddingTop + pill.compoundPaddingBottom <= pill.height)
        }
    }

    /** WCAG AA asks for 4.5. */
    @Test fun everyStateIsEasyToRead() {
        for (theme in Theme.entries) everyStateIsEasyToRead(ContextThemeWrapper(context, theme.style))
        val (first, second, third) = Theme.entries.map { ContextThemeWrapper(context, it.style) }
        for (colour in listOf(R.color.back, R.color.card, R.color.edge, R.color.text, R.color.plain)) {
            assertEquals("three themes", 3, setOf(first, second, third).map { it.getColor(colour) }.toSet().size)
        }
        for (look in Look.entries.filter { it.back != R.color.card }) assertEquals("$look", 1, setOf(first, second, third).map { it.getColor(look.back) }.toSet().size)
    }

    private fun everyStateIsEasyToRead(context: android.content.Context) {
        fun light(colour: Int) = android.graphics.Color.luminance(context.getColor(colour)) + 0.05
        fun contrast(one: Int, two: Int) = listOf(light(one), light(two)).sorted().let { (dark, bright) -> bright / dark }
        for (look in Look.entries) {
            assertTrue("$look ${contrast(look.text, look.back)}", contrast(look.text, look.back) >= 4.5)
            // A full colour stands out from the card (3 is what WCAG asks of shapes), except for the usual "online".
            if (!look.quiet && look != Look.ON) assertTrue("$look on a card", contrast(look.back, R.color.card) >= 3)
        }
        for (words in listOf(R.color.text, R.color.dim, R.color.title, R.color.good, R.color.warn, R.color.bad)) {
            for (back in listOf(R.color.back, R.color.card)) assertTrue(contrast(words, back) >= 4.5)
        }
        val cards = listOf(R.color.person_head, R.color.person_inside, R.color.own_head, R.color.own_inside)
        for (back in cards) {
            for (words in listOf(R.color.text, R.color.dim, R.color.hours_text, R.color.hint_text, R.color.busy_back)) assertTrue(contrast(words, back) >= 4.5)
        }
        for (look in Look.entries.filter { it.bare }) {
            for (back in cards) assertTrue("$look", contrast(look.text, back) >= 4.5)
        }
        // This phone: its title, its sign, and its label on its own card.
        for (back in listOf(R.color.own_head, R.color.own_inside)) {
            assertTrue(contrast(R.color.own_band, back) >= 4.5)
            assertTrue(contrast(R.color.own_back, back) >= 3)
        }
        assertEquals("every card has its own colour", cards.size, cards.map(context::getColor).toSet().size)
        assertTrue(contrast(R.color.text, R.color.plain) >= 4.5)
        assertEquals("no two states look the same", Look.entries.size, Look.entries.map { context.getColor(it.text) to context.getColor(it.back) }.toSet().size)
    }

    private fun View.colour() = (background as android.graphics.drawable.ColorDrawable).color

    /** The colour of the sign before a name, at a place where both signs are filled. */
    private fun View.sign(): Int? {
        val sign = findViewById<TextView>(R.id.name).compoundDrawablesRelative[0] ?: return null
        val size = sign.bounds.width()
        val drawn = android.graphics.Bitmap.createBitmap(size, size, android.graphics.Bitmap.Config.ARGB_8888)
        sign.draw(android.graphics.Canvas(drawn))
        return drawn.getPixel(size * 3 / 24, size / 2)
    }

    private fun DevicesActivity.show(id: Int) = onScreen {
        val view = findViewById<View>(id)
        (view.parent.parent as android.widget.ScrollView).scrollTo(0, view.top)
    }

    /** This phone above the list and in it, alone, with another device of the same person, and
     * while the router does not list it. */
    private fun ownPhone(language: String, name: String = "$language-d47-own") = atHome(language) {
        fun line(name: String) = lines().first { name in it.said(R.id.name) }
        fun shown(id: Int) = onScreen { findViewById<View>(id).isShown }
        val (head, band) = getColor(R.color.own_head) to getColor(R.color.own_band)
        assertEquals("my-phone · ${getString(R.string.via_wifi)}", read(R.id.own_name).replace(Regex("[\u2066-\u2069]"), ""))
        assertTrue(FakeRouter.PHONE_IP in read(R.id.own_ip) && FakeRouter.PHONE in read(R.id.own_mac) && !shown(R.id.own_note))
        for (id in listOf(R.id.own_copy_ip, R.id.own_copy_mac)) onScreen { check(findViewById<Button>(id)) }
        waitFor(40) { onScreen { hasWindowFocus() } } // Android lets only the window in front copy
        press(R.id.own_copy_ip)
        assertEquals(FakeRouter.PHONE_IP, copied())
        press(R.id.own_copy_mac)
        assertEquals(FakeRouter.PHONE, copied())
        assertEquals(listOf(head, band), onScreen { line("my-phone").run { listOf(colour(), sign()) } })
        picture("$name-top")
        onScreen {
            Shelf(context).save(Book(mapOf(FakeRouter.PHONE to "Zed", FakeRouter.KID_CABLE to "Zed", FakeRouter.PC to "Sam", FakeRouter.TV to "Sam")))
        }
        press(R.id.refresh)
        waitForWork()
        assertTrue("always the first", onScreen { "Zed" in lines().first().said(R.id.name) })
        assertEquals(listOf(head, band), onScreen { line("Zed").run { listOf(colour(), sign()) } })
        assertEquals(listOf(getColor(R.color.person_head), getColor(R.color.text)), onScreen { line("Sam").run { listOf(colour(), sign()) } })
        assertEquals("this phone inside its card", listOf(band, null), onScreen { listOf(line("my-phone").sign(), line("Kid-Phone-Ethernet").sign()) })
        val mine = getString(R.string.device_mine)
        assertEquals(listOf(true, true, false, false), listOf("Zed", "my-phone", "Kid-Phone-Ethernet", "Sam").map { mine in state(it).split(" · ") })
        assertTrue("Zed" in read(R.id.own_name))
        checkPills()
        show(R.id.own)
        picture("$name-person")
        router.hosts[0].active = false
        press(R.id.refresh)
        waitForWork()
        assertEquals(getString(R.string.own_unlisted), read(R.id.own_note))
        assertTrue(FakeRouter.PHONE_IP in read(R.id.own_ip) && shown(R.id.own_ip))
        assertFalse("no address is made up", shown(R.id.own_mac) || shown(R.id.own_name) || onScreen { findViewById<View>(R.id.own_copy_mac).isEnabled })
        show(R.id.own)
        picture("$name-unlisted")
    }

    @Test fun ownPhoneInArabic() = ownPhone("ar")

    @Test fun ownPhoneInEnglish() = ownPhone("en")

    @Test fun ownPhoneWithTheBiggestText() {
        Settings(context).textSize = Settings.TEXT_SIZES.last()
        try {
            ownPhone("ar", "ar-d48-biggest-own")
        } finally {
            Settings(context).textSize = 100
        }
    }

    private fun colours(language: String) = atHome(language) {
        tap("desktop")
        choose(R.string.protect)
        tap("tv")
        choose(R.string.cut)
        choose(R.string.until_i_restore)
        agree(R.color.stop)
        press(R.id.refresh)
        waitForWork()
        picture("$language-d42-colours")
        fun back(vararg words: String) = onScreen {
            val pills = inside(findViewById(R.id.list)).filterIsInstance<Pills>().flatMap { all -> (0 until all.childCount).map { all.getChildAt(it) as TextView } }
            (pills.first { it.text.toString() in words }.background as android.graphics.drawable.GradientDrawable).color!!.defaultColor
        }
        fun back(words: Int) = back(getString(words))
        assertEquals(getColor(R.color.safe_back), back(R.string.device_protected))
        assertEquals(getColor(R.color.own_back), back(R.string.device_mine))
        assertEquals(getColor(R.color.cut_back), back(R.string.device_cut_open))
        // Quiet when more than 5 seconds went by between the two looks.
        assertEquals(getColor(R.color.on_back), back(getString(R.string.device_online), getString(R.string.device_quiet)))
        assertEquals(listOf(R.color.wifi_back, R.color.cable_back).map(::getColor), listOf(back(R.string.via_wifi), back(getString(R.string.via_cable, isolated("LAN4")))))
    }

    /** The second count comes by itself, while nobody touches the screen. */
    private fun whoIsBusy(language: String, name: String = "$language-d43-busy") {
        Work.nextCount = 6 // less says nothing about now
        router.hosts[0] = FakeRouter.Host(FakeRouter.PHONE, "my-phone", FakeRouter.PHONE_IP, signal = -41)
        atHome(language) {
            onScreen { Shelf(context).save(Book(mapOf(FakeRouter.KID to "Sam", FakeRouter.KID_CABLE to "Sam"))) }
            press(R.id.refresh)
            waitForWork()
            assertEquals(getString(R.string.device_online), state("tv").substringBefore(" · "))
            assertEquals(getString(R.string.usage_soon), read(R.id.traffic))
            fun place() = onScreen { IntArray(2).also(findViewById<View>(R.id.usage)::getLocationOnScreen)[1] }
            val before = place()
            router.move("LAN4", down = 30_000_000, up = 900_000)
            waitFor(20) { onScreen { Work.home!!.usage!!.now != null && !Work.uncounted } }
            waitFor { router.session == null }
            assertFalse("nothing shows that it counted", onScreen { Work.busy })
            assertEquals(listOf("tv", "desktop").map { getString(R.string.device_quiet) }, listOf("tv", "desktop").map { state(it).substringBefore(" · ") })
            assertTrue(state("Sam"), state("Sam").startsWith(getString(R.string.device_busy)))
            assertTrue(state("Kid-Phone-Ethernet"), state("Kid-Phone-Ethernet").startsWith(getString(R.string.device_busy)))
            assertTrue(read(R.id.traffic), getString(R.string.usage_quiet) in read(R.id.traffic) && "LAN4" in read(R.id.traffic))
            checkPills()
            picture(name)
            if (Settings(context).textSize == 100) assertEquals("nothing moves under a finger", before, place())
            val logins = router.count(FakeRouter.LOGIN)
            press(R.id.usage)
            val said = onScreen { dialog!!.findViewById<TextView>(R.id.note).text.toString() }
            assertTrue(said, "Sam" in said && "LAN4" in said && getString(R.string.usage_note) in said && getString(R.string.usage_wait) !in said)
            picture("$name-usage")
            choose(R.string.close)
            tap("my-phone")
            assertTrue(asked(), getString(R.string.device_signal, getString(R.string.signal_3), signalText(-41)) in asked())
            picture("$name-menu")
            choose(R.string.close)
            Thread.sleep(8000)
            assertEquals("it counts once and not for ever", logins, router.count(FakeRouter.LOGIN))
            tap("Kid-Phone-Ethernet")
            choose(R.string.cut)
            choose(getString(R.string.which_all, "2"))
            choose(R.string.until_i_restore)
            agree(R.color.stop)
            assertFalse(state("Sam"), getString(R.string.device_busy) in state("Sam"))
        }
    }

    @Test fun whoIsBusyInArabic() = whoIsBusy("ar")

    @Test fun whoIsBusyInEnglish() = whoIsBusy("en")

    @Test fun whoIsBusyWithTheBiggestText() {
        Settings(context).textSize = Settings.TEXT_SIZES.last()
        try {
            whoIsBusy("ar", "ar-d44-biggest-busy")
        } finally {
            Settings(context).textSize = 100
        }
    }

    /** The line with how long ago, and the report about one device. */
    private fun whenItWasHere(language: String, name: String = "$language-d45-last") {
        Work.nextCount = 6
        val now = LocalDateTime.now()
        router.hosts[0] = FakeRouter.Host(FakeRouter.PHONE, "my-phone", FakeRouter.PHONE_IP, signal = -41)
        for ((hours, on) in listOf(5L to true, 3L to false, 2L to true)) router.join(FakeRouter.PHONE, on, now.minusHours(hours))
        router.join(FakeRouter.TV, false, now.minusMinutes(12))
        for (host in router.hosts) if (host.mac in listOf(FakeRouter.TV, FakeRouter.KID_CABLE)) host.active = false
        router.hosts += FakeRouter.Host("00:00:5E:00:53:31", "visitor", "192.168.1.33", signal = -66)
        Settings(context).devicesShown = "ALL"
        atHome(language) {
            val shelf = Shelf(context)
            val id = org.json.JSONObject(shelf.presence()!!).getString("router")
            val day = 86_400L
            val seconds = System.currentTimeMillis() / 1000
            fun seen(ago: Long) = listOf(Sighting(seconds - ago, seconds - ago, Sight.ONLINE))
            val old = Presence.of(shelf.presence(), id)
            shelf.notePresence(old.copy(seen = old.seen + mapOf(FakeRouter.KID_CABLE to seen(3 * day + 60), FakeRouter.KID to seen(30 * day + 60))).toText(id))
            val counted = Usage.of(shelf.traffic(), id)!!
            shelf.noteTraffic(counted.copy(counts = counted.counts.map { it.copy(at = it.at - 4 * 3600) }).toText(id))
            for ((way, down) in listOf("LAN1" to 640_000_000L, "WIFI" to 1_300_000_000L)) router.move(way, down, down / 20)
            press(R.id.refresh)
            waitForWork()
            router.move("LAN1", down = 9_000_000)
            waitFor(20) { onScreen { Work.home!!.usage!!.now != null && !Work.uncounted } }
            waitFor { router.session == null }
            fun last(device: String) = onScreen { lines().first { device in it.said(R.id.name) }.findViewById<Pills>(R.id.last).words }
            fun said(words: Int, ago: Long) = getString(words, spanText(ago))
            assertEquals(listOf(said(R.string.glance_on, 2 * 3600)), last("my-phone"))
            assertEquals("there before the log begins", listOf(said(R.string.glance_over, 5 * 3600)), last("visitor"))
            assertEquals(listOf(said(R.string.glance_left, 12 * 60)), last("tv"))
            assertEquals(listOf(said(R.string.glance_last, 3 * day)), last("Kid-Phone-Ethernet"))
            assertEquals(listOf(said(R.string.glance_last, 30 * day)), last("Kid-Phone-Wireless"))
            assertTrue("${last("desktop")}", "Mb/s" in last("desktop").single())
            assertTrue(state("my-phone"), signalText(-41) in state("my-phone"))
            checkPills()
            picture(name)
            tap("my-phone")
            choose(R.string.timeline)
            val report = asked()
            for (hours in listOf(1L, 4L)) assertTrue(report, lastingText(hours * 3600) in report) // the break, and all together
            assertTrue(report, getString(R.string.timeline_note) in report && signalText(-41) in report)
            assertTrue(report, getString(R.string.timeline_shared, isolated("1")) in report && "1.3 GB".replace(' ', '\u00a0') in report)
            picture("$name-report")
            choose(R.string.close)
            tap("desktop")
            choose(R.string.timeline)
            assertTrue(asked(), getString(R.string.timeline_note_cable) in asked() && getString(R.string.timeline_alone) in asked())
            picture("$name-cable")
            choose(R.string.close)
        }
    }

    @Test fun whenItWasHereInArabic() = whenItWasHere("ar")

    @Test fun whenItWasHereInEnglish() = whenItWasHere("en")

    @Test fun whenItWasHereWithTheBiggestText() {
        Settings(context).textSize = Settings.TEXT_SIZES.last()
        try {
            whenItWasHere("ar", "ar-d46-biggest-last")
        } finally {
            Settings(context).textSize = 100
        }
    }

    /** A time is said as people do, and never longer than it was. */
    @Test fun agesAreSaidAsPeopleDo() {
        val ages = listOf(0L, 59, 60, 179, 300, 11 * 60, 15 * 60, 30 * 60, 3600, 5400, 7200, 3 * 3600, 11 * 3600, 86_400, 2 * 86_400, 3 * 86_400, 12 * 86_400, 30 * 86_400, 65 * 86_400)
        val arabic = listOf(
            "ثواني", "ثواني", "دقيقة", "دقيقتين", "5 دقايق", "11 دقيقة", "ربع ساعة", "نص ساعة", "ساعة", "ساعة ونص", "ساعتين", "3 ساعات", "11 ساعة",
            "يوم", "يومين", "3 أيام", "12 يوم", "شهر", "شهرين",
        )
        val english = listOf(
            "seconds", "seconds", "1 minute", "2 minutes", "5 minutes", "11 minutes", "15 minutes", "half an hour", "1 hour", "1 hour and a half", "2 hours",
            "3 hours", "11 hours", "1 day", "2 days", "3 days", "12 days", "1 month", "2 months",
        )
        for ((language, words) in listOf("ar" to arabic, "en" to english)) {
            Settings(context).language = language
            val said = Settings(context).apply(context)
            assertEquals(words, ages.map(said::spanText))
        }
    }

    // --- the list that is read again by itself ---------------------------------------------

    private fun live(action: () -> Unit) {
        Settings(context).run { live = true; liveSeconds = 10 }
        Work.nextCount = 6 // less says nothing about now
        action()
    }

    private fun DevicesActivity.shows(name: String) = onScreen { lines().any { name in it.said(R.id.name) } }

    /** Not a word about a change of the list may need a button. */
    private fun liveList(language: String, name: String = "$language-d49-live") = live {
        atHome(language) {
            assertTrue(onScreen { findViewById<CheckBox>(R.id.live).isChecked })
            assertTrue(read(R.id.live), read(R.id.live).endsWith(if (language == "ar") "ثواني" else "seconds"))
            val before = read(R.id.fresh)
            router.hosts.first { it.mac == FakeRouter.TV }.active = false
            router.hosts += FakeRouter.Host("00:00:5E:00:53:31", "visitor", "192.168.1.33")
            router.move("WIFI", down = 4_000_000, up = 300_000)
            waitFor(20) { shows("visitor") }
            assertFalse(onScreen { Work.busy })
            assertFalse("the one that left", shows("tv"))
            assertEquals(getString(R.string.devices_count, isolated("4"), isolated("6")), read(R.id.headline))
            assertTrue(read(R.id.fresh), read(R.id.fresh) != before)
            val shared = getString(R.string.device_shared, getString(R.string.way_wifi))
            for (name in listOf("visitor", "my-phone")) assertTrue(state(name), shared in state(name))
            assertFalse("on a cable of its own", shared in state("desktop"))
            assertEquals("nobody is guessed", 0, onScreen { Work.home!!.usage!!.devices.values.count { it.busy == true } })
            checkPills()
            picture(name)
            show(R.id.own)
            picture("$name-shared")
        }
    }

    @Test fun liveInArabic() = liveList("ar")

    @Test fun liveInEnglish() = liveList("en")

    @Test fun liveWithTheBiggestText() {
        Settings(context).textSize = Settings.TEXT_SIZES.last()
        try {
            liveList("ar", "ar-d50-biggest-live")
        } finally {
            Settings(context).textSize = 100
        }
    }

    @Test fun theLiveListStopsForQuestionsAndWhenItIsLeft() = live {
        fun logins() = router.count(FakeRouter.LOGIN)
        fun quiet(why: String) {
            waitFor { onScreen { !Work.measuring } && router.session == null }
            val before = logins()
            Thread.sleep(13_000)
            assertEquals(why, before, logins())
        }
        atHome {
            waitFor(20) { onScreen { Work.home!!.usage!!.now != null } }
            tap("desktop")
            quiet("a question is open")
            choose(R.string.close)
            var before = logins()
            waitFor(20) { logins() > before }
            press(R.id.live)
            assertFalse(Settings(context).live)
            quiet("switched off")
            before = logins()
            press(R.id.live)
            waitFor(5) { logins() > before } // at once
            waitFor { onScreen { !Work.measuring } } // so the next one is only planned
            onScreen { finish() }
            Thread.sleep(1000)
            quiet("nobody sees it")
        }
    }

    @Test fun aBusyRouterIsAskedAgain() = live {
        atHome {
            router.otherAdmin = true
            waitFor(20) { read(R.id.fresh) == getString(R.string.live_waits) }
            assertTrue("the list stays", shows("tv"))
            assertEquals("no message of a problem", getString(R.string.devices_count, isolated("4"), isolated("5")), read(R.id.headline))
            router.otherAdmin = false
            waitFor(20) { read(R.id.fresh) != getString(R.string.live_waits) }
        }
    }

    /** The router locks after three wrong ones. */
    @Test fun aWrongPasswordIsNotTriedAgainByItself() = live {
        atHome {
            vault.save(Login(router.host, FakeRouter.USER, "wrong", vault.load()!!.fingerprint))
            waitFor(20) { read(R.id.headline) == getString(R.string.saved_wrong) }
            assertEquals(1, router.failures)
            assertFalse(onScreen { findViewById<CheckBox>(R.id.live).isChecked })
            assertTrue("only for now", Settings(context).live)
            val logins = router.count(FakeRouter.LOGIN)
            Thread.sleep(13_000)
            assertEquals(1 to logins, router.failures to router.count(FakeRouter.LOGIN))
        }
    }

    @Test fun aButtonComesBeforeTheLiveList() {
        val real = Work.connect
        atHome {
            val asking = CountDownLatch(1)
            val logins = router.count(FakeRouter.LOGIN)
            onScreen {
                Work.connect = { context -> asking.countDown(); Thread.sleep(3000); real(context) }
                Work.follow(this)
            }
            assertTrue(asking.await(5, TimeUnit.SECONDS))
            Work.connect = real
            press(R.id.refresh)
            waitForWork()
            assertEquals("only what the button asked for", logins + 1, router.count(FakeRouter.LOGIN))
            assertTrue(getString(R.string.live_waits) != read(R.id.fresh))
        }
    }

    /** The router is in the middle of an answer to the list. */
    private fun DevicesActivity.whileItAsks(action: () -> Unit) {
        val real = router.clock
        val asked = CountDownLatch(1)
        router.clock = { asked.countDown(); Thread.sleep(2000); real() }
        onScreen { Work.follow(this) }
        assertTrue(asked.await(10, TimeUnit.SECONDS))
        router.clock = real
        action()
    }

    @Test fun theRouterIsNeverAskedByTwo() = atHome {
        whileItAsks {
            press(R.id.refresh)
            waitForWork()
        }
        assertEquals(getString(R.string.devices_count, isolated("4"), isolated("5")), read(R.id.headline))
        assertNull(router.session)
    }

    @Test fun leavingEndsWhatIsAsked() = atHome {
        fun lists() = router.calls.toList().count { it.path == FakeRouter.DEVICES }
        val before = lists()
        whileItAsks { onScreen { finish() } }
        waitFor(20) { onScreen { !Work.measuring } }
        assertEquals("nobody sees the answer", before, lists())
    }

    @Test fun aLineStaysUnderAFinger() = atHome {
        fun touch(action: Int) = onScreen {
            val now = SystemClock.uptimeMillis()
            MotionEvent.obtain(now, now, action, 1f, 1f, 0).run { dispatchTouchEvent(this); recycle() }
        }
        fun news() = onScreen { Work.onChange!!(); lines().first() }
        touch(MotionEvent.ACTION_DOWN)
        val line = onScreen { lines().first() }
        assertTrue(news() === line)
        touch(MotionEvent.ACTION_UP)
        waitFor(3) { onScreen { lines().first() } !== line }
    }

    /** The colours are chosen in the settings, and every screen has them. */
    private fun themed(language: String, theme: Theme) {
        val main = open(language)
        assertEquals(main.getString(R.string.theme_navy), main.getString(Settings(context).look.label))
        val again = tests.addMonitor(MainActivity::class.java.name, null, false)
        main.press(R.id.settings)
        main.pressLine(main.getString(R.string.theme, main.getString(R.string.theme_navy)))
        main.pressLine(main.getString(theme.label))
        val now = again.waitForActivityWithTimeout(15_000) as MainActivity // Android draws it again
        tests.removeMonitor(again)
        assertEquals(theme, Settings(context).look)
        val back = ContextThemeWrapper(context, theme.style).getColor(R.color.back)
        assertEquals(back, now.getColor(R.color.back))
        val name = "$language-t-${theme.name.lowercase()}"
        picture("$name-main")
        onScreen { now.finish() }
        atHome(language) {
            onScreen { Shelf(context).save(Book(mapOf(FakeRouter.KID to "Sam", FakeRouter.KID_CABLE to "Sam"), guarded = setOf(FakeRouter.PC))) }
            tap("tv")
            choose(R.string.cut)
            choose(R.string.length_30d)
            val question = onScreen { dialog!!.findViewById<TextView>(R.id.question).text.toString() }
            val ends = listOf(10L, 0L).map { moment(weip.endOf(LocalDateTime.now().minusSeconds(it), weip.LONGEST)) } // a minute may have passed
            assertTrue(question, question in ends.map { getString(R.string.ask_cut_long, isolated("tv"), it) })
            agree(R.color.stop, "$name-ask")
            assertEquals(setOf(FakeRouter.TV), router.offline(LocalDateTime.now().plusDays(10).withHour(12)))
            assertTrue(state("tv"), ends.any { state("tv").startsWith(getString(R.string.device_cut_until, it)) })
            picture("$name-devices")
            tap("tv")
            assertTrue(asked(), getString(R.string.device_cut_far, "").take(40) in asked())
            picture("$name-menu")
            choose(R.string.restore)
            waitForWork()
            assertEquals(emptySet<String>(), router.offline())
        }
    }

    @Test fun charcoalInArabic() = themed("ar", Theme.CHARCOAL)

    @Test fun greenInEnglish() = themed("en", Theme.GREEN)

    @Test fun greenInArabic() = themed("ar", Theme.GREEN)

    @Test fun aButtonWaitsForTheSecondCount() {
        val real = Work.connect
        atHome {
            val counting = CountDownLatch(1)
            val logins = router.count(FakeRouter.LOGIN)
            onScreen {
                Work.connect = { context -> counting.countDown(); Thread.sleep(3000); real(context) }
                Work.count(this)
            }
            assertTrue(counting.await(5, TimeUnit.SECONDS))
            Work.connect = real
            press(R.id.refresh) // the router lets in one at a time
            waitForWork()
            assertEquals(getString(R.string.devices_count, isolated("4"), isolated("5")), read(R.id.headline))
            assertEquals(logins + 2, router.count(FakeRouter.LOGIN))
        }
    }

    @Test fun coloursInArabic() = colours("ar")

    @Test fun coloursInEnglish() = colours("en")

    private fun DevicesActivity.pressInside(id: Int) = assertTrue(onScreen { dialog!!.findViewById<View>(id).performClick() })

    /** Turns the hands of the clock that a button opens. */
    private fun DevicesActivity.setTime(button: Int, hour: Int, picture: String? = null) {
        pressInside(button)
        picture?.let(::picture)
        onScreen {
            clock!!.updateTime(hour, 0)
            clock!!.getButton(AlertDialog.BUTTON_POSITIVE).performClick()
        }
    }

    private fun ruleNames() = router.rules.toList().associate { it["RuleName"].toString() to router.macsOf(it).toSet() }

    private fun dailyHours(language: String) = atHome(language) {
        onScreen { Shelf(context).save(Book(mapOf(FakeRouter.KID to "Sam", FakeRouter.KID_CABLE to "Sam"))) }
        press(R.id.refresh)
        waitForWork()
        tap("Sam")
        choose(R.string.daily)
        choose(getString(R.string.which_all, "2"))
        picture("$language-d30-daily")
        setTime(R.id.daily_start, 17, "$language-d31-clock")
        setTime(R.id.daily_end, 17)
        assertEquals(getString(R.string.daily_midnight), onScreen { dialog!!.findViewById<TextView>(R.id.daily_result).text.toString() })
        picture("$language-d32-refused")
        fun canSave() = onScreen { inside(dialog!!.window!!.decorView).filterIsInstance<Button>().single { it.text.toString() == getString(R.string.save) }.isEnabled }
        assertTrue("nothing to save", !canSave())
        choose(R.string.save)
        assertTrue("still open", onScreen { dialog!!.isShowing } && router.rules.isEmpty())
        pressInside(R.id.usual_1)
        assertTrue(canSave())
        choose(R.string.save)
        waitForWork()
        assertEquals(mapOf("weip-daily-2200-0600-1111111" to setOf(FakeRouter.KID, FakeRouter.KID_CABLE)), ruleNames())
        val sam = words(weip.Message(Text.DONE_DAILY, getString(R.string.person_all, isolated("Sam"), "2")))
        assertEquals(sam, read(R.id.headline))
        tap("tv")
        choose(R.string.daily)
        setTime(R.id.daily_start, 23)
        onScreen { (0 until 7).forEach { day -> // only the nights before Friday and Saturday
            val name = resources.getStringArray(R.array.days)[day]
            inside(dialog!!.findViewById(R.id.daily_week)).filterIsInstance<android.widget.CheckBox>().first { it.text.toString() == name }.isChecked = day in 3..4
        } }
        choose(R.string.save)
        waitForWork()
        assertEquals(setOf(FakeRouter.TV), ruleNames()["weip-daily-2300-0600-0001100"])
        tap("desktop")
        choose(R.string.cut)
        choose(R.string.until_i_restore)
        agree(R.color.stop)
        picture("$language-d33-hours")
        tap("Sam")
        choose(R.string.daily)
        choose(getString(R.string.which_all, "2"))
        choose(R.string.daily_off)
        waitForWork()
        assertEquals(setOf("weip-daily-2300-0600-0001100", "weip-dev-open"), ruleNames().keys)
        tap("my-phone")
        choose(R.string.daily)
        choose(R.string.save)
        checkQuestion(R.color.stop)
        answer(R.id.no)
        assertEquals(2, router.rules.size)
    }

    /** Summer time begins on the phone, and the router's clock does not have it. */
    private fun clocksChange(language: String) = atHome(language) {
        val winter = router.clock
        val summer = { winter().minusHours(1) }
        fun look() { press(R.id.refresh); waitForWork() }
        tap("tv")
        choose(R.string.daily)
        choose(R.string.save)
        waitForWork()
        assertEquals(setOf("weip-daily-2200-0600-1111111"), ruleNames().keys)
        router.clock = summer
        look()
        assertEquals(mapOf("weip-daily-2100-0500-1111111" to setOf(FakeRouter.TV)), ruleNames())
        assertTrue(state("tv"), "22:00" in state("tv"))
        tap("tv")
        assertTrue(asked(), getString(R.string.daily_drifted) !in asked())
        choose(R.string.daily)
        setTime(R.id.daily_end, 0)
        choose(R.string.save)
        waitForWork()
        assertEquals(getString(R.string.daily_clock), read(R.id.headline))
        router.clock = winter
        look()
        tap("tv")
        choose(R.string.daily)
        setTime(R.id.daily_end, 0)
        choose(R.string.save)
        waitForWork()
        router.clock = summer
        look()
        assertEquals("they do not fit there", setOf("weip-daily-2200-0000-1111111"), ruleNames().keys)
        tap("tv")
        assertTrue(asked(), getString(R.string.daily_drifted) in asked())
        picture("$language-d51-drifted")
    }

    @Test fun clocksChangeInArabic() = clocksChange("ar")

    @Test fun clocksChangeInEnglish() = clocksChange("en")

    // --- cuts that this phone begins -----------------------------------------------------------

    private val plans = PlanShelf(context)

    private fun alarms() = shell("dumpsys alarm").lines().count { "Alarm{" in it && context.packageName in it }

    private fun told(id: Int) = context.getSystemService(NotificationManager::class.java).activeNotifications.firstOrNull { it.id == id }
        ?.notification?.extras?.getCharSequence("android.title")?.toString()

    private fun Screen.result() = onScreen { dialog!!.findViewById<TextView>(R.id.plan_result).text.toString() }

    /** Is there a button with these words, and can it be pressed? */
    private fun Screen.offers(label: Int) = onScreen {
        inside(dialog!!.window!!.decorView).filterIsInstance<Button>().any { it.isShown && it.isEnabled && it.text.toString() == getString(label) }
    }

    private fun Screen.lookFor(label: Int) = onScreen {
        inside(dialog!!.window!!.decorView).filterIsInstance<Button>().first { it.text.toString() == getString(label) }.run { requestRectangleOnScreen(Rect(0, 0, width, height), true) }
    }

    /** Planned with the buttons, begun by a real alarm of Android, and stopped again. */
    private fun later(language: String, name: String = "$language-e1") = atHome(language) {
        assertEquals("nothing wakes the phone without a plan", 0, alarms())
        tap("tv")
        picture("$name-menu")
        choose(R.string.cut)
        assertTrue(asked(), getString(R.string.later_now_note) in asked())
        assertTrue("open end", offers(R.string.until_i_restore) && offers(R.string.length_30d))
        picture("$name-now")
        choose(R.string.later_15)
        assertTrue(asked(), getString(R.string.later_note) in asked())
        assertFalse("it needs an end that the router keeps", offers(R.string.until_i_restore) || offers(R.string.length_30d))
        picture("$name-later")
        choose(R.string.later_other)
        type(R.id.second, "7")
        choose(R.string.days)
        assertTrue("too far away", onScreen { dialog!!.findViewById<EditText>(R.id.second).error != null })
        choose(R.string.hours)
        assertFalse(offers(R.string.later_other))
        choose(R.string.length_5m)
        val began = System.currentTimeMillis() / 1000
        agree(R.color.main, "$name-ask")
        val plan = plans.load().plans.single()
        assertEquals(listOf(FakeRouter.TV) to 5, plan.keys to plan.length)
        assertTrue("$plan", plan.at % 60 == 0L && plan.at - began in 7 * 3600 - 5L..7 * 3600 + 65L)
        assertEquals(words(weip.Message(Text.DONE_PLAN, "tv")), read(R.id.headline))
        assertTrue(state("tv"), getString(R.string.device_planned, moment(plan.at)) in state("tv"))
        assertTrue("set", alarms() > 0)
        checkPills()
        picture("$name-planned")
        assertTrue("nothing was sent", router.rules.isEmpty())
        // Seven hours later.
        plans.edit { agenda -> agenda.copy(plans = agenda.plans.map { it.copy(at = System.currentTimeMillis() / 1000 / 60 * 60, length = 60) }) }
        waitFor(60) { ruleNames().values.flatten() == listOf(FakeRouter.TV) }
        waitForWork()
        waitFor { told(Notices.PLAN) != null }
        assertTrue(told(Notices.PLAN), "tv" in told(Notices.PLAN)!!)
        assertNull(told(Notices.PLAN_PROBLEM))
        assertEquals("nothing is left to do", 0, alarms())
        waitFor(20) { !WorkService.up }
    }

    @Test fun laterInArabic() = later("ar")

    @Test fun laterInEnglish() = later("en")

    @Test fun laterWithTheBiggestText() {
        val settings = Settings(context)
        settings.textSize = Settings.TEXT_SIZES.last()
        try {
            later("ar", "ar-e2-biggest")
            repeated("ar", "ar-e4-biggest")
        } finally {
            settings.textSize = 100
        }
    }

    /** No button or field of the open dialog reaches out of the row that holds it. */
    private fun Screen.nothingIsCut() = onScreen {
        for (view in inside(dialog!!.window!!.decorView).filter { it is TextView && it.isShown }) {
            val row = view.parent as View
            assertTrue("${(view as TextView).text}: ${view.top}..${view.bottom} of ${row.height}", view.top >= 0 && view.bottom <= row.height)
        }
    }

    private fun repeated(language: String, name: String = "$language-e3") = atHome(language) {
        PlanAlarm.ring = false // it may be 18:00 right now
        tap("tv")
        choose(R.string.plans)
        assertTrue(asked(), getString(R.string.plans_none) in asked())
        choose(R.string.periods)
        picture("$name-periods")
        nothingIsCut()
        choose(R.string.more_periods)
        assertTrue(result(), "18:00" in result() && "20:00" in result() && "21:00" in result())
        fun side(line: Int, id: Int) = onScreen { (dialog!!.findViewById<ViewGroup>(R.id.plan_lines).getChildAt(line)).findViewById<View>(id).performClick() }
        fun time(line: Int, id: Int, hour: Int) {
            side(line, id)
            onScreen { clock!!.updateTime(hour, 0); clock!!.getButton(AlertDialog.BUTTON_POSITIVE).performClick() }
        }
        time(1, R.id.one, 18)
        assertEquals(getString(R.string.periods_overlap), result())
        assertFalse(offers(R.string.start_plan))
        picture("$name-overlap")
        time(1, R.id.one, 10)
        time(1, R.id.two, 11)
        repeat(4) { choose(R.string.more_periods) }
        assertFalse("six are enough", offers(R.string.more_periods))
        for (line in 5 downTo 2) side(line, R.id.less)
        lookFor(R.string.start_plan)
        picture("$name-two")
        choose(R.string.start_plan)
        assertEquals(listOf(18 * 60 to 19 * 60, 10 * 60 to 11 * 60), plans.load().plans.single().periods)

        tap("tv")
        choose(R.string.plans)
        choose(R.string.repeat)
        picture("$name-repeat")
        nothingIsCut()
        val times = onScreen { inside(dialog!!.window!!.decorView).filterIsInstance<EditText>().first { it.isShown } }
        onScreen { times.setText("9") }
        assertEquals(words(weip.Message(Text.REPEAT_FULL, 4)), result())
        onScreen { times.setText("") }
        assertFalse("no number", offers(R.string.start_plan))
        onScreen { times.setText("3") }
        onScreen { inside(dialog!!.window!!.decorView).first { it.contentDescription == getString(R.string.less_of, getString(R.string.repeat_gap)) }.performClick() }
        choose(R.string.repeat_regular)
        choose(R.string.repeat_until_round)
        assertTrue(result(), getString(R.string.plan_regular, spanText(300)) in result())
        lookFor(R.string.start_plan)
        picture("$name-regular")
        choose(R.string.start_plan)
        val plan = plans.load().plans.last()
        assertEquals(listOf(3, 5, 5) to listOf(false, false), listOf(plan.times, plan.length, plan.gap) to listOf(plan.random, plan.again))
        tap("tv")
        choose(R.string.plans)
        val said = onScreen { inside(dialog!!.window!!.decorView).filterIsInstance<TextView>().map { it.text.toString() } }
        for (one in plans.load().plans) assertTrue("$said", said.any { describe(one) in it })
        picture("$name-list")
        choose(R.string.stop_plan)
        waitForWork()
        assertEquals(listOf(plan.id), plans.load().plans.map { it.id })
    }

    @Test fun repeatedInArabic() = repeated("ar")

    @Test fun repeatedInEnglish() = repeated("en")

    @Test fun whoMayNotBeCutAgainAndAgain() = atHome {
        PlanAlarm.ring = false
        tap("my-phone")
        choose(R.string.plans)
        assertTrue(asked(), getString(R.string.repeat_guarded) in asked())
        assertFalse(offers(R.string.repeat))
        choose(R.string.periods)
        choose(R.string.start_plan)
        answerAndGoOn()
        onScreen { dialog!!.findViewById<View>(R.id.no).performClick() }
        assertEquals("only after two answers", Agenda(), plans.load())
        tap("tv")
        choose(R.string.guest)
        choose(R.string.length_1h)
        agree(R.color.main)
        tap("tv")
        choose(R.string.plans)
        assertFalse("a guest", offers(R.string.periods) || offers(R.string.repeat))
    }

    private fun daytime(language: String) = atHome(language) {
        PlanAlarm.ring = false
        tap("tv")
        choose(R.string.daily)
        setTime(R.id.daily_start, 10)
        setTime(R.id.daily_end, 11)
        val said = onScreen { dialog!!.findViewById<TextView>(R.id.daily_result).text.toString() }
        assertEquals(getString(R.string.daily_daytime, isolated("10:00"), isolated("11:00")), said)
        assertTrue(offers(R.string.save_period))
        lookFor(R.string.save_period)
        picture("$language-e5-daytime")
        choose(R.string.save_period)
        waitForWork()
        assertEquals(listOf(600 to 660), plans.load().plans.single().periods)
        assertTrue("the router was not asked", router.rules.isEmpty())
        // Hours that the router has are replaced.
        plans.save(Agenda())
        tap("tv")
        choose(R.string.daily)
        pressInside(R.id.usual_1)
        choose(R.string.save)
        waitForWork()
        assertEquals(1, router.rules.size)
        tap("tv")
        choose(R.string.daily)
        setTime(R.id.daily_start, 10)
        setTime(R.id.daily_end, 11)
        choose(R.string.save_period)
        waitForWork()
        assertTrue("${ruleNames()}", router.rules.isEmpty())
        assertEquals(1, plans.load().plans.size)
    }

    @Test fun daytimeInArabic() = daytime("ar")

    @Test fun daytimeInEnglish() = daytime("en")

    /** As when the phone is out: told once, and tried again without a word. */
    @Test fun aPhoneThatIsNotAtHomeTriesAgain() {
        open("en").run {
            link()
            onScreen { finish() }
        }
        val logins = router.count(FakeRouter.LOGIN)
        val home = Work.connect
        Work.connect = { throw AppError(Text.NO_WIFI) }
        val minute = System.currentTimeMillis() / 1000 / 60 * 60
        plans.edit { it.add(Plan(PlanKind.ONCE, listOf(FakeRouter.TV), at = minute, length = 60)) }
        val words = Settings(context).apply(context)
        waitFor(60) { told(Notices.PLAN_PROBLEM) != null }
        assertEquals(words.words(PlanNews(Text.PLAN_WAITS, problem = weip.Message(Text.NO_WIFI))), told(Notices.PLAN_PROBLEM))
        waitForWork()
        assertTrue("again later", alarms() > 0)
        val next = plans.load().next(minute)!! - System.currentTimeMillis() / 1000
        assertTrue("$next", next in 20..61)
        assertEquals(logins, router.count(FakeRouter.LOGIN))
        // After the phone was turned off and on, or the app was updated.
        Work.connect = home
        PlanAlarm.ring = false
        plans.edit { it.copy(tries = emptyMap()) }
        assertEquals("Android has forgotten it", 0, alarms())
        PlanAlarm.ring = true
        onScreen { PlanAlarm().onReceive(context, Intent(Intent.ACTION_BOOT_COMPLETED)) }
        waitFor(60) { router.rules.isNotEmpty() }
        waitForWork()
        waitFor(20) { !WorkService.up }
    }

    @Test fun anAccessPointIsNotCounted() {
        Work.nextCount = 6
        router.hosts.first { it.mac == FakeRouter.PC }.port = "LAN4"
        atHome("ar") {
            router.move("LAN4", down = 30_000_000, up = 900_000)
            waitFor(20) { onScreen { Work.home!!.usage!!.now != null && !Work.uncounted } }
            waitFor { !onScreen { Work.measuring } }
            val shared = getString(R.string.device_shared, isolated("LAN4"))
            assertTrue(state("desktop"), shared in state("desktop"))
            picture("ar-e6-shared")
            tap("desktop")
            assertTrue(asked(), getString(R.string.hub_hint) in asked())
            choose(R.string.close)
            tap("Kid-Phone-Ethernet")
            choose(R.string.hub)
            waitForWork()
            assertTrue(state("Kid-Phone-Ethernet"), getString(R.string.device_hub) in state("Kid-Phone-Ethernet"))
            assertTrue(state("desktop"), getString(R.string.device_busy) in state("desktop"))
            checkPills()
            picture("ar-e6-hub")
            tap("Kid-Phone-Ethernet")
            assertTrue(asked(), getString(R.string.hub_note) in asked())
            choose(R.string.not_hub)
            waitForWork()
            assertEquals(emptySet<String>(), Shelf(context).load().hubs)
        }
    }

    @Test fun plansComeFromTheComputerAndGoBack() {
        Settings(context).language = "ar"
        PlanAlarm.ring = false
        val theirs = Agenda().add(Plan(PlanKind.HOURS, listOf(FakeRouter.TV), periods = listOf(600 to 660))).plans.single()
        plans.edit { it.add(Plan(PlanKind.HOURS, listOf(FakeRouter.KID), periods = listOf(60 to 120))) }
        // What the computer writes, which is what this phone sends without the place.
        val sent = JSONObject(String(Base64.getUrlDecoder().decode(Handover.back("", Agenda(listOf(theirs)), setOf(FakeRouter.PC)).substringAfter("take="))))
        sent.put("v", 1).put("names", JSONObject(mapOf(FakeRouter.TV to "التليفزيون"))).put("protected", org.json.JSONArray()).put("from", "http://192.168.1.7:8080")
        val book = Base64.getUrlEncoder().withoutPadding().encodeToString(sent.toString().toByteArray())
        val app = follow("intent://names?book=$book#Intent;scheme=weip;package=${context.packageName};end")
        for (words in listOf("التليفزيون", app.describe(theirs), app.getString(R.string.handover_note_plans))) assertTrue(app.asked(), words in app.asked())
        picture("ar-e7-plans")
        assertEquals("only after a yes", 1, plans.load().plans.size)
        app.choose(R.string.save)
        assertEquals(app.getString(R.string.handover_done), app.asked())
        assertEquals(theirs.id to true, plans.load().plans.last().run { id to both })
        assertEquals(setOf(FakeRouter.PC), Shelf(context).load().hubs)
        assertEquals("http://192.168.1.7:8080", Settings(context).computer)
        picture("ar-e7-kept")
        var page: Uri? = null
        val watch = object : Instrumentation.ActivityMonitor() {
            override fun onStartActivity(intent: Intent) = if (intent.action == Intent.ACTION_VIEW) Instrumentation.ActivityResult(0, null).also { page = intent.data } else null
        }
        tests.addMonitor(watch)
        app.choose(R.string.plans_send)
        waitFor { page != null }
        tests.removeMonitor(watch)
        assertTrue("$page", "$page".startsWith("http://192.168.1.7:8080/#take="))
        assertTrue(plans.load().plans.all { it.both })
        onScreen { app.finish() }
    }

    // --- around the prayers ------------------------------------------------------------------

    private val cuts get() = PrayerShelf(context)
    private val moment: Long get() = System.currentTimeMillis() / 1000

    private fun plain(text: CharSequence) = text.toString().replace(Regex("[\u2066-\u2069]"), "")

    /** Everything that can be read on the screen itself. */
    private fun Screen.shown() = onScreen { inside(window.decorView).filterIsInstance<TextView>().filter { it.isShown }.map { plain(it.text) } }

    /** Presses what has this text on the screen itself, after a look at all of its buttons. */
    private fun Screen.push(label: String) = onScreen {
        val buttons = inside(window.decorView).filterIsInstance<Button>().filter { it.isShown }
        buttons.forEach { if (it !is CheckBox) check(it) }
        val button = buttons.firstOrNull { plain(it.text).startsWith(label) }
        assertTrue("$label is not in ${buttons.map { it.text }}", button != null && button.isEnabled && (button.performClick() || button is CheckBox))
    }

    private fun Screen.push(label: Int) = push(getString(label))

    private fun Screen.offersHere(label: Int) = getString(label) in shown()

    private fun <T : Activity> next(screen: Class<T>, action: () -> Unit): T {
        val opened = tests.addMonitor(screen.name, null, false)
        action()
        val app = opened.waitForActivityWithTimeout(15_000)
        tests.removeMonitor(opened)
        assertTrue("${screen.simpleName} did not open", app != null)
        waitForWork()
        @Suppress("UNCHECKED_CAST")
        return app as T
    }

    private fun Screen.scrollTo(id: Int) = onScreen { findViewById<View>(id).run { requestRectangleOnScreen(Rect(0, 0, width, height), true) } }

    private fun aroundPrayers(language: String, name: String = "$language-g") = atHome(language) {
        PlanAlarm.ring = false
        val list = next(PrayerActivity::class.java) { press(R.id.prayers) }
        assertTrue(list.offersHere(R.string.prayer_none))
        for (sky in Sky.entries) assertTrue(sky.name, list.nameOf(sky) in list.shown())
        picture("$name-1-times")
        val edit = next(PrayerEditActivity::class.java) { list.press(R.id.new_cut) }
        assertEquals(getString(R.string.prayer_nobody), edit.read(R.id.result))
        assertFalse(onScreen { edit.findViewById<View>(R.id.save).isEnabled })
        edit.push("tv")
        assertEquals("all five at first", 5, edit.plan.slots.count { it.on })
        picture("$name-2-new")
        edit.push(R.string.ui_prayer_each)
        edit.scrollTo(R.id.slots)
        picture("$name-3-each")
        // Asr begins at the adhan, and ends 20 minutes after it.
        onScreen { inside(edit.window.decorView).filterIsInstance<Button>().first { it.contentDescription?.startsWith(edit.nameOf(Sky.ASR)) == true }.performClick() }
        fun numbers() = onScreen { inside(edit.dialog!!.window!!.decorView).filterIsInstance<EditText>().filter { it.isShown } }
        picture("$name-4-slot")
        edit.nothingIsCut()
        numbers()[0].let { onScreen { it.setText("0") } }
        edit.choose(R.string.prayer_slot_by_adhan)
        numbers()[1].let { onScreen { it.setText("0") } }
        assertFalse("nothing is left of it", onScreen { inside(edit.dialog!!.window!!.decorView).filterIsInstance<Button>().first { it.text == getString(R.string.save) }.isEnabled })
        numbers()[1].let { onScreen { it.setText("20") } }
        edit.choose(R.string.save)
        assertEquals(Slot("asr", anchor = Sky.ASR, before = 0, after = true, minutes = 20), edit.plan.slots.first { it.id == "asr" })
        edit.push(edit.nameOf(Sky.FAJR)) // off
        edit.scrollTo(R.id.result)
        picture("$name-5-result")
        val whole = PrayerBook().copy(plans = listOf(edit.plan.copy(id = "x", keys = listOf(FakeRouter.TV))))
        edit.press(R.id.save)
        waitForWork()
        waitFor { list.offersHere(R.string.ui_prayer_edit) }
        val plan = cuts.load().plans.single()
        assertEquals(listOf(FakeRouter.TV) to 4, plan.keys to plan.slots.count { it.on })
        assertEquals("tv", plan.name)
        assertEquals("this phone is known", listOf(FakeRouter.PHONE), cuts.load().own)

        // It may be the time of one of them right now.
        val already = whole.running(whole.plans[0], moment) != null
        assertEquals(list.shown().joinToString(), if (already) setOf(FakeRouter.TV) else emptySet<String>(), router.offline())
        if (already) {
            list.push(R.string.ui_prayer_release)
            waitForWork()
        }
        picture("$name-6-plan")
        list.push(R.string.ui_prayer_cut_now)
        picture("$name-7-now")
        list.choose(spanText(30 * 60))
        waitForWork()
        assertEquals("${list.shown()} ${router.problems}", setOf(FakeRouter.TV), router.offline())
        assertTrue("${list.shown()}", "tv" in list.read(R.id.headline))
        picture("$name-8-cut")
        list.push(R.string.ui_prayer_more)
        waitForWork()
        assertEquals("longer", setOf(FakeRouter.TV), router.offline(LocalDateTime.now().plusMinutes(37)))
        list.push(R.string.ui_prayer_release)
        waitForWork()
        assertEquals(emptySet<String>(), router.offline())
        assertTrue("${router.rules}", router.rules.isEmpty())

        list.push(R.string.ui_prayer_stop)
        picture("$name-9-stop")
        val coming = cuts.load().run { comingPart(plans[0], moment)!! }
        onScreen { inside(list.dialog!!.window!!.decorView).filterIsInstance<Button>().first { it.isShown }.performClick() }
        waitForWork()
        assertTrue(cuts.load().run { parts(plans[0], moment, 8) }.first { it.key == coming.key }.skipped)
        list.push(R.string.ui_prayer_stop)
        list.choose(R.string.prayer_stop_always)
        waitForWork()
        assertFalse(cuts.load().plans.single().enabled)
        assertTrue(list.offersHere(R.string.prayer_off))
        list.push(R.string.ui_prayer_on)
        waitForWork()
        assertTrue(cuts.load().plans.single().enabled)

        list.press(R.id.place)
        picture("$name-10-place")
        list.nothingIsCut()
        fun setting(words: Int) = onScreen { inside(list.dialog!!.window!!.decorView).filterIsInstance<Button>().first { plain(it.text).startsWith(getString(words)) }.performClick() }
        setting(R.string.prayer_city)
        picture("$name-11-city")
        list.choose(R.string.city_aswan)
        waitForWork()
        setting(R.string.prayer_setting_adjust)
        onScreen { inside(list.dialog!!.window!!.decorView).filterIsInstance<EditText>().first { it.isShown }.setText("-3") }
        picture("$name-12-adjust")
        list.nothingIsCut()
        list.choose(R.string.save)
        waitForWork()
        list.choose(R.string.close)
        assertEquals(Place(City.ASWAN, adjust = listOf(-3, 0, 0, 0, 0)), cuts.load().place)
        list.press(R.id.pause)
        list.choose(R.string.prayer_days_3)
        waitForWork()
        assertTrue(cuts.load().paused > moment + 2 * 86400 - 3600)
        picture("$name-13-holiday")
        assertTrue(list.offersHere(R.string.ui_prayer_resume))
        list.press(R.id.pause)
        waitForWork()
        assertEquals(0L, cuts.load().paused)
        onScreen { list.finish() }
    }

    @Test fun aroundPrayersInArabic() = aroundPrayers("ar")

    @Test fun aroundPrayersInEnglish() = aroundPrayers("en")

    @Test fun aroundPrayersWithTheBiggestText() {
        val settings = Settings(context)
        settings.textSize = Settings.TEXT_SIZES.last()
        try {
            aroundPrayers("ar", "ar-g-biggest")
        } finally {
            settings.textSize = 100
        }
    }

    @Test fun everyoneNeedsTwoMoreAnswers() = atHome {
        PlanAlarm.ring = false
        val list = next(PrayerActivity::class.java) { press(R.id.prayers) }
        val edit = next(PrayerEditActivity::class.java) { list.press(R.id.new_cut) }
        edit.press(R.id.who_all)
        assertTrue(getString(R.string.prayer_all_note) in edit.read(R.id.result))
        edit.push(R.string.prayer_template_ramadan)
        assertEquals(listOf("maghrib", "taraweeh"), edit.plan.slots.filter { it.on }.map { it.id })
        edit.press(R.id.save)
        edit.answerAndGoOn()
        assertEquals(getString(R.string.prayer_sure_all_again), onScreen { edit.dialog!!.findViewById<TextView>(R.id.question).text.toString() })
        onScreen { edit.dialog!!.findViewById<View>(R.id.no).performClick() }
        assertEquals("only after two answers", 0, cuts.load().plans.size)
        edit.press(R.id.who_others)
        edit.press(R.id.save)
        waitForWork()
        assertEquals(Who.OTHERS to false, cuts.load().plans.single().run { who to sure })
        onScreen { list.finish() }
    }

    /** A cut by the clock of the place, which begins in this minute. */
    private fun soonCut(minutes: Int = 0) = Place().wall(moment + minutes * 60).let {
        PrayerPlan(listOf(Slot("x1", anchor = null, clock = it.hour * 60 + it.minute, before = 0, minutes = 60)), keys = listOf(FakeRouter.TV), name = "tv", updated = 1)
    }

    @Test fun anAlarmCutsAndTells() {
        open("ar").run {
            link()
            onScreen { finish() }
        }
        cuts.edit { it.set(it.place, 0, 1).keep(soonCut(), 1) }
        waitFor(60) { ruleNames().values.flatten() == listOf(FakeRouter.TV) }
        waitForWork()
        waitFor { told(Notices.PRAYER) != null }
        assertTrue(told(Notices.PRAYER), "tv" in told(Notices.PRAYER)!!)
        assertNull(told(Notices.PRAYER_PROBLEM))
        assertTrue("tomorrow again", alarms() > 0)
        waitFor(20) { !WorkService.up }
    }

    @Test fun nothingIsLostWhileAnotherThreadReads() {
        PlanAlarm.ring = false
        val shelf = Shelf(context)
        var over = false
        val reader = kotlin.concurrent.thread { while (!over) listOf(Shelf(context).load(), PrayerShelf(context).load()) }
        try {
            for (n in 1..300) {
                shelf.edit { it.copy(names = mapOf(FakeRouter.TV to "tv $n")) }
                assertEquals("tv $n", shelf.load().names[FakeRouter.TV])
                cuts.edit { it.set(it.place, n % 20, n.toLong()) }
                assertEquals(n.toLong(), cuts.load().placeAt)
            }
        } finally {
            over = true
            reader.join()
        }
    }

    @Test fun theNoticeBeforeCanSkipIt() {
        open("ar").run {
            link()
            onScreen { finish() }
        }
        val logins = router.count(FakeRouter.LOGIN)
        cuts.edit { it.set(it.place, 10, 1).keep(soonCut(6), 1) }
        waitFor(60) { told(Notices.SOON) != null }
        Thread.sleep(8_000) // at first it hangs over the other windows
        shell("cmd statusbar expand-notifications")
        Thread.sleep(1_000)
        picture("ar-g-14-notice")
        shell("cmd statusbar collapse")
        val notice = context.getSystemService(NotificationManager::class.java).activeNotifications.single { it.id == Notices.SOON }.notification
        val said = "${notice.extras.getCharSequence("android.text")}"
        assertTrue("$said: nobody has asked the router for its name", "tv" in said && FakeRouter.TV !in said)
        notice.actions.single().actionIntent.send()
        waitFor { cuts.load().marks.values.any(Mark::skip) }
        waitFor { told(Notices.SOON) == null }
        waitForWork()
        assertTrue(cuts.load().run { parts(plans[0], moment) }.first { it.start > moment }.skipped)
        assertEquals("nothing had to be asked", logins, router.count(FakeRouter.LOGIN))
        assertTrue(router.rules.isEmpty())
    }

    /** What the computer does with the plans, without its program. */
    private class Pc(@Volatile var book: PrayerBook) : AutoCloseable {
        private val server = java.net.ServerSocket(0, 5, java.net.InetAddress.getByName("127.0.0.1"))
        val at = "http://127.0.0.1:${server.localPort}"
        val keys = java.util.Collections.synchronizedList(mutableListOf<String>())

        init {
            kotlin.concurrent.thread {
                while (true) {
                    val line = try {
                        server.accept()
                    } catch (e: java.io.IOException) {
                        break
                    }
                    line.use {
                        val input = it.getInputStream().buffered()
                        val head = StringBuilder()
                        while (!head.endsWith("\r\n\r\n")) head.append(input.read().toChar())
                        val body = ByteArray(Regex("Content-Length: (\\d+)").find(head)!!.groupValues[1].toInt()) { input.read().toByte() }
                        keys += Regex("X-WE-IP-Key: (\\S+)").find(head)!!.groupValues[1]
                        book = book.merge(PrayerBook.read(JSONObject(String(body))))
                        it.getOutputStream().write("HTTP/1.0 200 OK\r\n\r\n${toJson(mapOf("prayers" to book.toMap(), "ready" to true))}".toByteArray())
                    }
                }
            }
        }

        override fun close() = server.close()
    }

    @Test fun phoneAndComputerKeepTheSamePlans() {
        PlanAlarm.ring = false
        Settings(context).language = "ar"
        val key = "ab12".repeat(16)
        fun plan(id: String, vararg devices: String) = PrayerPlan(listOf(Slot("asr", anchor = Sky.ASR)), keys = devices.toList(), id = id, updated = 5)
        Pc(PrayerBook(plans = listOf(plan("pc", FakeRouter.KID)))).use { pc ->
            val sent = mapOf(
                "v" to 1, "names" to mapOf(FakeRouter.KID to "ابني"), "protected" to emptyList<String>(),
                "from" to pc.at, "pass" to key, "prayers" to pc.book.toMap(),
            )
            val book = Base64.getUrlEncoder().withoutPadding().encodeToString(toJson(sent).toByteArray())
            val app = follow("intent://names?book=$book#Intent;scheme=weip;package=${context.packageName};end")
            for (words in listOf("ابني", app.getString(R.string.handover_computer, isolated(pc.at.removePrefix("http://"))))) assertTrue(app.asked(), words in app.asked())
            picture("ar-g-15-handover")
            assertTrue("only after a yes", cuts.load().plans.isEmpty() && Settings(context).prayerComputer == null)
            app.choose(R.string.save)
            waitForWork()
            assertEquals(listOf("pc"), cuts.load().plans.map { it.id })
            assertEquals(listOf(key), pc.keys.toList())
            assertTrue(Settings(context).run { prayerReady && prayerMet > 0 && prayerProblem == null })
            onScreen { app.dialog?.dismiss() }

            // Something new on both sides.
            cuts.change { it.keep(plan("phone", FakeRouter.TV), 6) }
            pc.book = pc.book.keep(plan("later", FakeRouter.PC), 7)
            assertTrue(Settings(context).prayerWaits)
            onScreen { Work.plans(context, hand = true) }
            waitForWork()
            assertEquals(setOf("pc", "phone", "later"), cuts.load().plans.map { it.id }.toSet())
            assertEquals(cuts.load().plans.toSet(), pc.book.plans.toSet())
            assertFalse(Settings(context).prayerWaits)

            // It is turned off, and that is said.
            pc.close()
            cuts.change { it.remove("later", 8) }
            onScreen { Work.plans(context, hand = true) }
            waitForWork()
            assertTrue(Settings(context).prayerWaits)
            val list = next(PrayerActivity::class.java) { onScreen { app.startActivity(Intent(app, PrayerActivity::class.java)) } }
            assertTrue("${list.shown()}", list.shown().any { list.getString(R.string.computer_silent) in it })
            picture("ar-g-16-computer-off")
            onScreen { list.finish(); app.finish() }
        }
    }

    @Test fun plansGoIntoAFileAndComeBack() {
        PlanAlarm.ring = false
        val book = PrayerBook().set(Place(City.LUXOR), 5, 3).keep(soonCut(120), 4)
        cuts.save(book)
        val file = File(context.cacheDir, "plans.json")
        Settings(context).language = "en"
        val list = tests.startActivitySync(Intent(context, PrayerActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) as PrayerActivity
        onScreen { list.export(Uri.fromFile(file)) }
        assertEquals(list.getString(R.string.prayer_exported), list.asked())
        cuts.save(PrayerBook())
        onScreen { list.take(Uri.fromFile(file)) }
        waitForWork()
        assertEquals(book.place to book.plans, cuts.load().run { place to plans })
        file.writeText("[1]")
        onScreen { list.take(Uri.fromFile(file)) }
        assertEquals(list.getString(R.string.prayer_file_damaged), list.asked())
        file.delete()
        onScreen { list.take(Uri.fromFile(file)) }
        assertEquals(list.getString(R.string.prayer_file_failed), list.asked())
        onScreen { list.finish() }
    }

    /** The launcher draws it, which knows nothing of the themes of the app. */
    @Test fun theIconIsBlackInEveryTheme() {
        val black = 0xff0f1216.toInt()
        val kind = android.util.TypedValue()
        for (theme in Theme.entries) {
            val look = ContextThemeWrapper(context, theme.style)
            look.resources.getValue(R.color.icon_back, kind, true)
            assertTrue("a colour and not a file or a question to the theme", kind.type in android.util.TypedValue.TYPE_FIRST_COLOR_INT..android.util.TypedValue.TYPE_LAST_COLOR_INT)
            assertEquals(black, kind.data)
        }
        val icon = context.packageManager.getApplicationIcon(context.packageName) as android.graphics.drawable.AdaptiveIconDrawable
        val image = android.graphics.Bitmap.createBitmap(432, 432, android.graphics.Bitmap.Config.ARGB_8888)
        val canvas = android.graphics.Canvas(image)
        icon.background.setBounds(0, 0, 432, 432)
        icon.background.draw(canvas)
        for (x in listOf(0, 200, 431)) for (y in listOf(0, 200, 431)) assertEquals(Integer.toHexString(image.getPixel(x, y)), black, image.getPixel(x, y))
        icon.setBounds(0, 0, 432, 432)
        image.eraseColor(0)
        icon.draw(canvas)
        val file = File(context.getExternalFilesDir(null), "icon.png")
        file.outputStream().use { image.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, it) }
        shell("cp ${file.path} /sdcard/weip/ar-e8-icon.png")
    }

    @Test fun dailyHoursInArabic() = dailyHours("ar")

    @Test fun dailyHoursInEnglish() = dailyHours("en")

    private fun homeSettings(language: String) = atHome(language) {
        val before = router.lan
        press(R.id.guest_wifi)
        waitForWork()
        picture("$language-d34-guest")
        choose(R.string.guest_wifi_turn_on)
        agree(R.color.main)
        assertEquals(true, router.guest!!["Enable"])
        assertEquals(getString(R.string.done_guest_wifi_on), read(R.id.headline))
        press(R.id.guest_wifi)
        waitForWork()
        choose(R.string.guest_wifi_turn_off)
        agree(R.color.stop)
        assertEquals(false, router.guest!!["Enable"])
        router.guest = router.guest!! + ("SecMode" to "Basic")
        press(R.id.guest_wifi)
        waitForWork()
        picture("$language-d35-guest-weak")
        val offered = onScreen { inside(dialog!!.window!!.decorView).filterIsInstance<Button>().filter { it.isShown }.map { it.text.toString() } }
        assertEquals(listOf(getString(R.string.close)), offered)
        choose(R.string.close)
        press(R.id.home_dns)
        waitForWork()
        picture("$language-d40-dns")
        val directions = onScreen { inside(dialog!!.window!!.decorView).filterIsInstance<Button>().filter { it.isShown }.map { it.layout.getParagraphDirection(0) } }
        assertEquals("labels that begin with an English name", setOf(if (language == "ar") -1 else 1), directions.toSet())
        choose(R.string.dns_cloudflare)
        agree(R.color.main)
        assertEquals("1.1.1.3", router.lan["DNSServerone"])
        press(R.id.home_dns)
        waitForWork()
        picture("$language-d41-dns-on")
        choose(R.string.dns_before)
        agree(R.color.main)
        assertEquals(before, router.lan)
        assertEquals(getString(R.string.done_dns_before), read(R.id.headline))
    }

    @Test fun guestWifiAndDnsInArabic() = homeSettings("ar")

    @Test fun guestWifiAndDnsInEnglish() = homeSettings("en")

    private fun wholeHome(language: String) = atHome(language) {
        tap("tv")
        choose(R.string.cut)
        choose(R.string.until_i_restore)
        agree(R.color.stop)
        press(R.id.cut_all)
        choose(R.string.length_30m)
        agree(R.color.stop, "$language-d18-everyone", hold = true)
        assertEquals(router.hosts.map { it.mac }.toSet(), router.offline())
        assertEquals(getString(R.string.done_cut_all), read(R.id.headline))
        assertEquals(getString(R.string.restore_everyone), read(R.id.cut_all))
        assertEquals(getString(R.string.cut_others), read(R.id.cut_others))
        picture("$language-d19-all-cut")
        bottom()
        picture("$language-d20-restore")
        press(R.id.cut_others)
        choose(R.string.length_5m)
        agree(R.color.stop, hold = true)
        assertFalse(FakeRouter.PHONE in router.offline())
        assertEquals(getString(R.string.restore_others), read(R.id.cut_others))
        assertEquals(getString(R.string.cut_all), read(R.id.cut_all))
        press(R.id.cut_others)
        waitForWork()
        assertEquals("cut on its own", setOf(FakeRouter.TV), router.offline())
        assertEquals(getString(R.string.done_restored_home), read(R.id.headline))
        press(R.id.cut_all)
        choose(R.string.until_i_restore)
        agree(R.color.stop, hold = true)
        press(R.id.cut_all)
        waitForWork()
        assertEquals(setOf(FakeRouter.TV), router.offline())
    }

    @Test fun wholeHomeInArabic() = wholeHome("ar")

    @Test fun wholeHomeInEnglish() = wholeHome("en")

    private fun DevicesActivity.bottom() = onScreen {
        inside(window.decorView).first { it is android.widget.ScrollView }.let { it as android.widget.ScrollView }.fullScroll(View.FOCUS_DOWN)
    }

    @Test fun oneLinkOnlyAndBackAgain() = atHome {
        onScreen { Shelf(context).save(Book(mapOf(FakeRouter.KID to "Kid", FakeRouter.KID_CABLE to "Kid"))) }
        press(R.id.refresh)
        waitForWork()
        tap("(2 devices)")
        choose(R.string.cut)
        choose(getString(R.string.which_one, "Cable (LAN4)  Kid-Phone-Ethernet"))
        choose(R.string.until_i_restore)
        agree(R.color.stop)
        assertEquals(setOf(FakeRouter.KID_CABLE), router.offline())
        assertTrue(getString(R.string.person_partly_cut, "1", "2") in state("(2 devices)"))
        tap("Kid-Phone-Ethernet")
        choose(R.string.restore)
        waitForWork()
        assertEquals(emptySet<String>(), router.offline())
    }

    @Test fun ownPhoneNeedsTwoMoreAnswers() = atHome {
        tap("my-phone")
        choose(R.string.cut)
        answerAndGoOn()
        answerAndGoOn()
        choose(R.string.length_5m)
        onScreen { dialog!!.findViewById<View>(R.id.no).performClick() }
        assertEquals(0, router.count(FakeRouter.RULES, "create"))
        press(R.id.cut_others)
        choose(R.string.cancel)
        assertFalse(onScreen { Work.busy })
    }

    /** Yes to a question that is followed by another one. */
    private fun Screen.answerAndGoOn() = onScreen {
        val before = dialog
        assertTrue(before!!.findViewById<View>(R.id.yes).performClick())
        assertTrue(dialog !== before && dialog!!.isShowing)
    }

    @Test fun devicesAreAddedAllowedAndRemoved() {
        router.allowed = listOf(FakeRouter.PHONE, FakeRouter.PC, FakeRouter.TV)
        atHome {
            press(R.id.add)
            choose(R.string.save)
            assertTrue(onScreen { dialog!!.findViewById<EditText>(R.id.first).error != null })
            type(R.id.first, "New tablet")
            type(R.id.second, "00-00-5e-00-53")
            choose(R.string.save)
            assertTrue(onScreen { dialog!!.findViewById<EditText>(R.id.second).error != null })
            type(R.id.second, "\u200E00-00-5e-00-53-77\u200F") // as a chat in Arabic copies it
            onScreen { dialog!!.findViewById<android.widget.CheckBox>(R.id.check_wifi).isChecked = true }
            picture("en-d15-add")
            choose(R.string.save)
            waitForWork()
            assertTrue(FakeRouter.STRANGER in router.allowed!!)
            press(R.id.filter)
            picture("en-d16-filters")
            choose(getString(R.string.filter_count, getString(R.string.filter_all), "6"))
            assertEquals("New tablet", Shelf(context).load().names[FakeRouter.STRANGER])
            tap("New tablet")
            picture("en-d17-menu")
            choose(R.string.forget_device)
            agree(R.color.stop)
            agree(R.color.stop)
            assertEquals(listOf(FakeRouter.PHONE, FakeRouter.PC, FakeRouter.TV), router.allowed)
            assertTrue(onScreen { lines().none { "New tablet" in it.said(R.id.name) } })
            tap("my-phone")
            choose(R.string.wifi_off)
            agree(R.color.stop)
            assertEquals(words(weip.Message(Text.WIFI_GUARDED, "my-phone")), read(R.id.headline))
            tap("tv")
            choose(R.string.copy_mac)
        }
        assertEquals(1 + 1, router.count(FakeRouter.WIFI))
    }

    private fun openWifi(language: String) {
        router.allowed = listOf(FakeRouter.PHONE, FakeRouter.PC, FakeRouter.TV)
        atHome(language) {
            bottom()
            picture("$language-d22-open-button")
            press(R.id.wifi_mode)
            choose(R.string.length_2h)
            agree(R.color.stop, "$language-d23-open")
            assertNull("${read(R.id.headline)} ${router.problems}", router.allowed)
            assertEquals(getString(R.string.done_wifi_open), read(R.id.headline))
            assertEquals(getString(R.string.only_listed), read(R.id.wifi_mode))
            assertTrue(onScreen { findViewById<View>(R.id.notes).isShown })
            router.hosts += FakeRouter.Host(FakeRouter.STRANGER, "Visitor-Phone", "192.168.1.60")
            press(R.id.refresh)
            waitForWork()
            assertTrue(getString(R.string.device_not_listed) in state("Visitor-Phone"))
            picture("$language-d24-opened")
            press(R.id.wifi_mode)
            checkQuestion(R.color.main)
            picture("$language-d25-close")
            answer(R.id.no)
            tap("Visitor-Phone")
            choose(R.string.wifi_on)
            agree(R.color.main)
        }
        val main = open(language)
        assertTrue(onScreen { main.findViewById<View>(R.id.wifi_open).isShown })
        picture("$language-d26-main")
        onScreen { main.finish() }
        atHome(language) {
            press(R.id.wifi_mode)
            agree(R.color.main)
            assertEquals(getString(R.string.done_wifi_only), read(R.id.headline))
        }
        assertTrue(FakeRouter.STRANGER in router.allowed!!)
        assertNull(Shelf(context).wifiOpen())
    }

    @Test fun theWifiIsOpenedInArabic() = openWifi("ar")

    @Test fun theWifiIsOpenedInEnglish() = openWifi("en")

    @Test fun theWifiDoesNotCloseOnThisPhone() {
        router.allowed = listOf(FakeRouter.PC)
        atHome {
            press(R.id.wifi_mode)
            choose(R.string.until_i_restore)
            agree(R.color.stop)
            press(R.id.wifi_mode)
            assertEquals(words(weip.Message(Text.WIFI_LOCKOUT, "my-phone")), read(R.id.headline))
            assertNull(router.allowed)
        }
    }

    private fun reminders() = context.getSystemService(NotificationManager::class.java).activeNotifications.count { it.id == Notices.REMINDER }

    @Test fun thePhoneRemindsThatTheWifiIsOpen() {
        val list = weip.WifiList("1", "2.4GHz", false, 1, listOf(FakeRouter.PHONE))
        val shelf = Shelf(context)
        fun call() = tests.runOnMainSync { Reminder().onReceive(context, Intent(Intent.ACTION_BOOT_COMPLETED)) }
        shelf.noteWifiOpen(WifiOpen(listOf(list), LocalDateTime.now().plusHours(1)))
        assertEquals(LocalDateTime.now().plusHours(1).hour, shelf.wifiOpen()!!.until!!.hour)
        call()
        assertTrue("set", alarms() > 0)
        assertEquals("too early", 0, reminders())
        shelf.noteWifiOpen(WifiOpen(listOf(list), LocalDateTime.now().plusSeconds(1)))
        Thread.sleep(1500)
        call() // Android itself may take minutes
        waitFor { reminders() == 1 }
        shelf.noteWifiOpen(WifiOpen(emptyList()))
        waitFor { reminders() == 0 }
        assertEquals("cancelled", 0, alarms())
        call()
        assertEquals("closed, so nothing to say", 0, reminders())
    }

    private fun waitFor(seconds: Int = 10, fine: () -> Boolean) {
        val end = System.currentTimeMillis() + seconds * 1000
        while (!fine()) {
            assertTrue("nothing happened", System.currentTimeMillis() < end)
            Thread.sleep(100)
        }
    }

    @Test fun aDamagedBookStopsEverything() {
        File(context.filesDir, "devices.json").writeText("{")
        try {
            atHome {
                assertEquals(getString(R.string.book_damaged), read(R.id.headline))
                assertTrue(onScreen { lines().isEmpty() && !findViewById<View>(R.id.cut_others).isEnabled })
            }
        } finally {
            File(context.filesDir, "devices.json").delete()
        }
    }

    // --- updates -----------------------------------------------------------------------

    private val apk = File(context.applicationInfo.sourceDir)

    @Suppress("DEPRECATION")
    private val signer = Installer.signerOf(context.packageManager.getPackageInfo(context.packageName, PackageManager.GET_SIGNATURES))!!

    private fun offer(version: String) {
        val web = FakeWeb.offering(version, apk.readBytes())
        Work.connect = { Line(web, { PublicIp(null, false) }) }
    }

    @Test fun updateIsOfferedOnceItExists() {
        offer(BuildConfig.VERSION_NAME)
        val app = open("ar")
        assertFalse(onScreen { app.findViewById<View>(R.id.update).isShown })
        onScreen { Work.update(app) }
        waitForWork()
        assertEquals(Text.UPDATE_NONE, onScreen { Work.result!!.message.text })
        onScreen { app.finish() }

        offer("99.0")
        context.getSharedPreferences("settings", 0).edit().remove("looked_at").commit()
        val again = open("ar") // the daily look
        val end = System.currentTimeMillis() + 10_000
        while (!onScreen { again.findViewById<View>(R.id.update).isShown }) {
            assertTrue("no offer", System.currentTimeMillis() < end)
            Thread.sleep(100)
        }
        again.checkButtons()
        picture("ar-10-update")
        // This copy is not a newer one, and here it is not signed with the permanent key either.
        again.press(R.id.update)
        waitForWork()
        assertEquals(Text.UPDATE_REFUSED, onScreen { Work.result!!.message.text })
        assertFalse(File(context.cacheDir, "update.apk").exists())
        onScreen { again.finish() }
    }

    @Test fun onlyANewerAppWithTheRightKeyIsAccepted() {
        val code = BuildConfig.VERSION_CODE
        fun refused(installer: Installer, file: File) =
            assertEquals(Text.UPDATE_REFUSED, assertThrows(AppError::class.java) { installer.check(file) }.problem.text)
        Installer(context, signer, code - 1).check(apk)
        refused(Installer(context, signer, code), apk)
        refused(Installer(context, "0".repeat(64), code - 1), apk)
        refused(Installer(context, signer, code - 1), File(tests.context.applicationInfo.sourceDir)) // another app
        val broken = File(context.cacheDir, "broken.apk")
        broken.writeBytes(apk.readBytes().also { it[it.size / 2] = (it[it.size / 2] + 1).toByte() })
        refused(Installer(context, signer, code - 1), broken)
        broken.delete()
    }

    @Test fun androidAsksBeforeInstalling() {
        shell("appops set ${context.packageName} REQUEST_INSTALL_PACKAGES allow")
        val app = open("en")
        Installer(context).install(apk)
        fun asking() = "packageinstaller" in shell("dumpsys window").lines().filter { "mCurrentFocus" in it }.joinToString()
        val end = System.currentTimeMillis() + 30_000
        while (!asking()) {
            assertTrue("Android did not ask: ${onScreen { Work.result?.message }}", System.currentTimeMillis() < end)
            Thread.sleep(500)
        }
        picture("en-9-install")
        shell("input keyevent KEYCODE_BACK")
        while (onScreen { Work.result?.message?.text } != Text.CANCELLED) {
            assertTrue("the answer did not arrive", System.currentTimeMillis() < end)
            Thread.sleep(500)
        }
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

    /** Version 0.1.1 did not save the router's model. Its users must not have to link again. */
    @Test fun loginSavedByAnOlderVersionIsRead() {
        vault.save(Login("192.168.1.1", "admin", secret, "ab")) // makes the key
        val key = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }.getKey("router-login", null)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.ENCRYPT_MODE, key) }
        val old = toJson(mapOf("host" to "192.168.1.1", "user" to "admin", "password" to secret, "fingerprint" to "ab"))
        File(context.filesDir, "login.bin").writeBytes(cipher.iv + cipher.doFinal(old.toByteArray()))
        val login = vault.load()!!
        assertEquals(secret, login.password)
        assertEquals(ROUTERS.first().id, login.model)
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
