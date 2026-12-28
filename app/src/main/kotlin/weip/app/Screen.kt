package weip.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.text.SpannableStringBuilder
import android.text.Spanned
import android.text.style.ForegroundColorSpan
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import weip.AppError
import weip.Cleaner
import weip.Handover
import weip.edit

/** What the screens share: the language, news from `Work`, and the one dialog that is open. */
abstract class Screen : Activity() {
    var dialog: AlertDialog? = null
        private set

    protected val settings by lazy { Settings(this) }
    private val redraw: () -> Unit = { draw() }

    protected abstract fun draw()

    override fun attachBaseContext(base: Context) = super.attachBaseContext(Settings(base).apply(base))

    override fun onCreate(state: Bundle?) {
        setTheme(settings.look.style)
        super.onCreate(state)
        window.decorView.layoutDirection = resources.configuration.layoutDirection
    }

    override fun onStart() {
        super.onStart()
        Work.onChange = redraw
        draw()
    }

    override fun onStop() {
        // Closed and opened again quickly, the old screen may stop after the new one started.
        if (Work.onChange === redraw) Work.onChange = null
        super.onStop()
    }

    override fun onDestroy() {
        dialog?.dismiss()
        super.onDestroy()
    }

    protected fun onClick(id: Int, action: () -> Unit) = findViewById<View>(id).setOnClickListener { action() }

    protected fun label(id: Int) = findViewById<TextView>(id)

    protected fun enable(id: Int, on: Boolean) = enable(findViewById<View>(id), on)

    protected fun enable(view: View, on: Boolean) {
        view.isEnabled = on
        view.alpha = if (on) 1f else 0.45f
    }

    protected fun colour(tone: Tone?) = when (tone) {
        Tone.GOOD -> R.color.good
        Tone.WARN -> R.color.warn
        Tone.BAD -> R.color.bad
        Tone.PLAIN, null -> R.color.text
    }

    protected fun often(seconds: Int): String = resources.getQuantityString(R.plurals.live_often, seconds, isolated("$seconds"))

    /** Only while a job runs. */
    protected fun keepScreenOn() = window.run {
        val stayOn = WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
        if (Work.busy) addFlags(stayOn) else clearFlags(stayOn)
    }

    /** Once, and only when there will be something to say. */
    protected fun askForNotices() {
        if (Build.VERSION.SDK_INT < 33 || settings.askedNotices) return
        settings.askedNotices = true
        val notices = Manifest.permission.POST_NOTIFICATIONS
        if (checkSelfPermission(notices) != PackageManager.PERMISSION_GRANTED) requestPermissions(arrayOf(notices), 0)
    }

    protected fun copy(text: String) {
        getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText(null, text))
        // From Android 13 on, the system shows what was copied.
        if (Build.VERSION.SDK_INT < 33) Toast.makeText(this, R.string.copied, Toast.LENGTH_SHORT).show()
    }

    /** Takes private values out of text that leaves the phone. */
    protected fun cleaner(): Cleaner {
        val secret = try {
            Vault(this).load()?.password
        } catch (e: AppError) {
            null
        }
        val names = try {
            Shelf(this).load().names.values
        } catch (e: AppError) {
            emptyList()
        }
        val seen = Work.home?.rows.orEmpty().flatMap { listOf(it.name, it.device.name, it.device.host) }
        return Cleaner(listOfNotNull(secret), names + seen)
    }

    protected fun browse(page: String) = try {
        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(page)))
    } catch (e: ActivityNotFoundException) {
        copy(page) // no browser on this phone
    }

    // --- dialogs -----------------------------------------------------------------------

    protected fun show(title: Int, build: AlertDialog.Builder.() -> Unit) = show(getString(title), build)

    protected fun show(title: String, build: AlertDialog.Builder.() -> Unit): AlertDialog {
        dialog?.dismiss()
        return AlertDialog.Builder(this).setTitle(title).apply(build).create().also {
            it.window!!.decorView.layoutDirection = resources.configuration.layoutDirection
            it.show()
            dialog = it
        }
    }

    /** A question before something that cannot be taken back. Red deletes, or cuts the internet. */
    protected fun ask(title: Int, question: Int, colour: Int, hold: Boolean = false, action: () -> Unit) =
        ask(getString(title), getString(question), getString(title), colour, hold, action)

    /** With `hold` a short tap is not enough: for what cannot be undone, or cuts the whole home. */
    protected fun ask(title: String, question: String, yes: String, colour: Int, hold: Boolean = false, action: () -> Unit) {
        val form = layoutInflater.inflate(R.layout.ask, null)
        val box = show(title) { setView(form) }
        form.findViewById<TextView>(R.id.question).text = question
        form.findViewById<Button>(R.id.yes).run {
            text = yes
            backgroundTintList = getColorStateList(colour)
            val agree = {
                box.dismiss()
                action()
            }
            if (hold) mustHold(this, agree) else setOnClickListener { agree() }
        }
        form.findViewById<View>(R.id.hold_note).visibility = if (hold) View.VISIBLE else View.GONE
        form.findViewById<Button>(R.id.no).setOnClickListener { box.dismiss() }
    }

    @SuppressLint("ClickableViewAccessibility") // a short tap must do nothing, also one from a screen reader
    private fun mustHold(button: Button, action: () -> Unit) {
        val words = button.text
        val done = Runnable { action() }
        fun release() {
            button.removeCallbacks(done)
            button.isPressed = false
            button.text = words
        }
        button.setOnTouchListener { _, event ->
            val inside = event.x in 0f..button.width.toFloat() && event.y in 0f..button.height.toFloat()
            if (event.actionMasked == MotionEvent.ACTION_DOWN) {
                button.parent.requestDisallowInterceptTouchEvent(true) // or a small move would scroll
                button.isPressed = true
                button.setText(R.string.keep_holding)
                button.postDelayed(done, HOLD_MS)
            } else if (event.actionMasked != MotionEvent.ACTION_MOVE || !inside) {
                release()
            }
            true
        }
    }

    /** Paragraphs, each in its own colour. */
    protected fun coloured(vararg parts: Pair<String, Int>, between: String = "\n\n") = SpannableStringBuilder().apply {
        for ((words, colour) in parts) {
            if (isNotEmpty()) append(between)
            append(words, ForegroundColorSpan(getColor(colour)), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
        }
    }

    /** Gives the plans of this phone to the page that the computer has for phones. */
    protected fun sendPlans(to: String) {
        val agendas = PlanShelf(this)
        try {
            agendas.edit { it.shared() }
            browse(Handover.back(to, agendas.load(), Shelf(this).load().hubs, PrayerShelf(this).load()))
        } catch (e: AppError) {
            Work.tell(e.problem, Tone.BAD)
        }
    }

    /** One button of a menu. Two halves in a row share a line. `stays` leaves the menu open. What
     * is only `words` stands between the buttons. */
    protected class Choice(
        val label: String,
        val colour: Int = R.color.plain,
        val half: Boolean = false,
        val stays: Boolean = false,
        val words: Boolean = false,
        val action: () -> Unit = {},
    )

    /** A dialog with buttons below each other. Returns what is in it, for a menu with fields. */
    protected fun menu(title: String, note: CharSequence, choices: List<Choice>): View {
        val form = layoutInflater.inflate(R.layout.menu, null)
        form.findViewById<TextView>(R.id.note).run {
            text = note
            visibility = if (note.isEmpty()) View.GONE else View.VISIBLE
        }
        addTo(form.findViewById(R.id.choices), choices)
        show(title) { setView(form) }
        return form
    }

    protected fun addTo(column: LinearLayout, choices: List<Choice>) {
        val waiting = ArrayDeque(choices)
        while (waiting.isNotEmpty()) {
            val one = waiting.removeFirst()
            if (one.half && waiting.firstOrNull()?.half == true) {
                val pair = layoutInflater.inflate(R.layout.pair, column, false) as ViewGroup
                fill(pair.findViewById(R.id.one), one)
                fill(pair.findViewById(R.id.two), waiting.removeFirst())
                column.addView(pair)
            } else if (one.words) {
                column.addView((layoutInflater.inflate(R.layout.words, column, false) as TextView).also { it.text = one.label })
            } else {
                column.addView((layoutInflater.inflate(R.layout.action, column, false) as Button).also { fill(it, one) })
            }
        }
    }

    private fun fill(button: Button, choice: Choice) = button.run {
        text = choice.label
        backgroundTintList = getColorStateList(choice.colour)
        setOnClickListener {
            if (!choice.stays) dialog?.dismiss()
            choice.action()
        }
    }

    companion object {
        const val HOLD_MS = 1500L
    }
}
