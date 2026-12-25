package weip.app

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast

/** What the screens share: the language, news from `Work`, and the one dialog that is open. */
abstract class Screen : Activity() {
    var dialog: AlertDialog? = null
        private set

    protected val settings by lazy { Settings(this) }
    private val redraw: () -> Unit = { draw() }

    protected abstract fun draw()

    override fun attachBaseContext(base: Context) = super.attachBaseContext(Settings(base).apply(base))

    override fun onCreate(state: Bundle?) {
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

    protected fun enable(id: Int, on: Boolean) = findViewById<View>(id).run {
        isEnabled = on
        alpha = if (on) 1f else 0.45f
    }

    protected fun colour(tone: Tone?) = when (tone) {
        Tone.GOOD -> R.color.good
        Tone.WARN -> R.color.warn
        Tone.BAD -> R.color.bad
        Tone.PLAIN, null -> R.color.text
    }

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
    protected fun ask(title: Int, question: Int, colour: Int, action: () -> Unit) =
        ask(getString(title), getString(question), getString(title), colour, action)

    protected fun ask(title: String, question: String, yes: String, colour: Int, action: () -> Unit) {
        val form = layoutInflater.inflate(R.layout.ask, null)
        val box = show(title) { setView(form) }
        form.findViewById<TextView>(R.id.question).text = question
        form.findViewById<Button>(R.id.yes).run {
            text = yes
            backgroundTintList = getColorStateList(colour)
            setOnClickListener {
                box.dismiss()
                action()
            }
        }
        form.findViewById<Button>(R.id.no).setOnClickListener { box.dismiss() }
    }

    /** One button of a menu. Two halves in a row share a line. `stays` leaves the menu open. */
    protected class Choice(
        val label: String,
        val colour: Int = R.color.plain,
        val half: Boolean = false,
        val stays: Boolean = false,
        val action: () -> Unit = {},
    )

    /** A dialog with buttons below each other. Returns what is in it, for a menu with fields. */
    protected fun menu(title: String, note: String, choices: List<Choice>): View {
        val form = layoutInflater.inflate(R.layout.menu, null)
        form.findViewById<TextView>(R.id.note).run {
            text = note
            visibility = if (note.isEmpty()) View.GONE else View.VISIBLE
        }
        val column = form.findViewById<LinearLayout>(R.id.choices)
        val waiting = ArrayDeque(choices)
        while (waiting.isNotEmpty()) {
            val one = waiting.removeFirst()
            if (one.half && waiting.firstOrNull()?.half == true) {
                val pair = layoutInflater.inflate(R.layout.pair, column, false) as ViewGroup
                fill(pair.findViewById(R.id.one), one)
                fill(pair.findViewById(R.id.two), waiting.removeFirst())
                column.addView(pair)
            } else {
                column.addView((layoutInflater.inflate(R.layout.action, column, false) as Button).also { fill(it, one) })
            }
        }
        show(title) { setView(form) }
        return form
    }

    private fun fill(button: Button, choice: Choice) = button.run {
        text = choice.label
        backgroundTintList = getColorStateList(choice.colour)
        setOnClickListener {
            if (!choice.stays) dialog?.dismiss()
            choice.action()
        }
    }
}
