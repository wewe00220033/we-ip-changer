package weip.app

import android.Manifest
import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.ClipboardManager
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.text.method.HideReturnsTransformationMethod
import android.text.method.PasswordTransformationMethod
import android.view.View
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.TextView
import weip.ROUTERS
import weip.Updates

class MainActivity : Screen() {
    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        setTitle(R.string.app_name)
        setContentView(R.layout.main)
        onClick(R.id.change) { askChange() }
        onClick(R.id.copy) { copyIp() }
        onClick(R.id.update) { Work.update(this) }
        onClick(R.id.stop) { Work.stop() }
        onClick(R.id.check) { Work.check(this) }
        onClick(R.id.devices) { startActivity(Intent(this, DevicesActivity::class.java)) }
        onClick(R.id.link) { openLink() }
        onClick(R.id.history) { openHistory() }
        onClick(R.id.settings) { openSettings() }
        onClick(R.id.reboot) { askReboot() }
        onClick(R.id.copy_lines) { copyLines() }
    }

    override fun onStart() {
        super.onStart()
        Notices(this).clear()
        Work.lookForUpdate(this)
    }

    override fun onResume() {
        super.onResume()
        if (ChangeTile.take() && Vault(this).linked && !Work.busy) askChange()
    }

    private fun change() {
        if (Build.VERSION.SDK_INT >= 33 && !settings.askedNotices) {
            settings.askedNotices = true
            val notices = Manifest.permission.POST_NOTIFICATIONS
            if (checkSelfPermission(notices) != PackageManager.PERMISSION_GRANTED) requestPermissions(arrayOf(notices), 0)
        }
        Work.change(this)
    }

    private fun copyIp() {
        copy(Work.result?.ip ?: return)
    }

    /** The last job as it is on the screen, to send to someone who can help. */
    private fun copyLines() = copy(
        listOf("${getString(R.string.app_name)} ${BuildConfig.VERSION_NAME}", label(R.id.headline).text, label(R.id.lines).text)
            .joinToString("\n"),
    )

    override fun draw() {
        val linked = Vault(this).linked
        val result = Work.result
        label(R.id.badge).run {
            setText(if (linked) R.string.linked else R.string.not_linked_badge)
            setTextColor(getColor(if (linked) R.color.good else R.color.warn))
        }
        label(R.id.ip_label).setText(if (result?.previous != null) R.string.new_ip else R.string.current_ip)
        label(R.id.ip).text = result?.ip ?: "—"
        findViewById<View>(R.id.copy).visibility = if (result?.ip != null) View.VISIBLE else View.GONE
        label(R.id.update).run {
            val version = settings.update
            text = version?.let { getString(R.string.update_offer, isolated(it)) }
            visibility = if (version == null) View.GONE else View.VISIBLE
        }
        label(R.id.previous).run {
            text = result?.previous?.let { getString(R.string.previous_ip, isolated(it)) }
            visibility = if (text.isEmpty()) View.GONE else View.VISIBLE
        }
        label(R.id.headline).run {
            text = when {
                Work.busy -> getString(R.string.working)
                result != null -> words(result.message)
                else -> getString(if (linked) R.string.hint_ready else R.string.hint_link)
            }
            setTextColor(getColor(colour(if (Work.busy) null else result?.tone)))
        }
        label(R.id.lines).run {
            text = Work.lines.joinToString("\n") { "• " + words(it) }
            visibility = if (text.isEmpty()) View.GONE else View.VISIBLE
        }
        findViewById<View>(R.id.copy_lines).visibility = if (Work.lines.isEmpty() || Work.busy) View.GONE else View.VISIBLE
        findViewById<View>(R.id.progress).visibility = if (Work.busy) View.VISIBLE else View.INVISIBLE
        findViewById<View>(R.id.stop).visibility = if (Work.stoppable) View.VISIBLE else View.GONE
        findViewById<View>(R.id.change).visibility = if (Work.stoppable) View.GONE else View.VISIBLE
        for (id in listOf(R.id.change, R.id.check, R.id.devices, R.id.reboot)) enable(id, linked && !Work.busy)
        for (id in listOf(R.id.link, R.id.settings, R.id.update)) enable(id, !Work.busy)
        keepScreenOn()
    }

    // --- dialogs -----------------------------------------------------------------------

    private fun askChange() {
        if (settings.askChange) ask(R.string.change, R.string.ask_change, R.color.main, ::change) else change()
    }

    private fun openLink() {
        val form = layoutInflater.inflate(R.layout.link, null)
        val host = form.findViewById<EditText>(R.id.host)
        val user = form.findViewById<EditText>(R.id.user)
        val password = form.findViewById<EditText>(R.id.password)
        host.setText(ROUTERS.first().defaultHost)
        user.setText(ROUTERS.first().defaultUser)
        form.findViewById<Button>(R.id.paste).setOnClickListener {
            val copied = getSystemService(ClipboardManager::class.java).primaryClip
            val text = copied?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(this)
            val clean = cleaned(text.toString().takeIf { text != null }.orEmpty())
            if (clean.isEmpty()) password.error = getString(R.string.nothing_to_paste) else password.setText(clean)
            password.setSelection(password.length())
        }
        form.findViewById<CheckBox>(R.id.show).setOnCheckedChangeListener { _, on ->
            password.transformationMethod =
                if (on) HideReturnsTransformationMethod.getInstance() else PasswordTransformationMethod.getInstance()
            password.setSelection(password.length())
        }
        val box = show(R.string.link) {
            setView(form)
            setPositiveButton(R.string.save, null)
            setNegativeButton(R.string.close, null)
        }
        // Set here and not above, so that the dialog stays open when something is missing.
        box.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
            if (password.length() == 0) {
                password.error = getString(R.string.password_empty)
            } else {
                box.dismiss()
                Work.link(this, cleaned(host.text.toString()), cleaned(user.text.toString()), password.text.toString())
            }
        }
    }

    /** Copied text often brings spaces, line breaks or invisible signs that no password has. */
    private fun cleaned(text: String) = text
        .filterNot { it.category == CharCategory.FORMAT || it.category == CharCategory.CONTROL }.trim()

    private fun openHistory() {
        val events = History(this).read().joinToString("\n\n") {
            val what = getString(if (it.changed) R.string.event_changed else R.string.event_unchanged)
            "${isolated(it.time)}\n$what\n" + if (it.changed) isolated("${it.before} → ${it.after}") else isolated(it.before)
        }
        show(R.string.history) {
            setMessage(events.ifEmpty { getString(R.string.history_empty) })
            setPositiveButton(R.string.close, null)
            if (events.isNotEmpty()) {
                setNegativeButton(R.string.copy_history) { _, _ -> copy(events) }
                setNeutralButton(R.string.clear_history) { _, _ -> askClearHistory() }
            }
        }
    }

    private fun askClearHistory() =
        ask(R.string.clear_history, R.string.ask_clear_history, R.color.stop) { History(this).clear() }

    private fun askReboot() = ask(R.string.reboot, R.string.ask_reboot, R.color.stop) { Work.reboot(this) }

    private fun openSettings() {
        val pages = mutableListOf(
            getString(R.string.check_update, isolated(BuildConfig.VERSION_NAME)) to { Work.update(this) },
            getString(R.string.language, Settings.LANGUAGES[settings.language]) to {
                val tags = Settings.LANGUAGES.keys.toList()
                choose(R.string.language_title, Settings.LANGUAGES.values.toList(), tags.indexOf(settings.language)) {
                    settings.language = tags[it]
                }
            },
            getString(R.string.text_size, isolated("${settings.textSize}%")) to {
                val sizes = Settings.TEXT_SIZES
                choose(R.string.text_size_title, sizes.map { "$it%" }, sizes.indexOf(settings.textSize)) {
                    settings.textSize = sizes[it]
                }
            },
            getString(R.string.attempts, settings.attempts.toString()) to {
                val numbers = Settings.ATTEMPTS
                choose(R.string.attempts_title, numbers.map { "$it" }, numbers.indexOf(settings.attempts)) {
                    settings.attempts = numbers[it]
                }
            },
            getString(R.string.ask_first, getString(if (settings.askChange) R.string.yes else R.string.no)) to {
                settings.askChange = !settings.askChange
                openSettings() // with the new answer
            },
        )
        if (Vault(this).linked) pages += getString(R.string.forget) to { askForget() }
        pages += getString(R.string.about) to { openAbout() }
        show(R.string.settings) {
            setItems(pages.map { it.first }.toTypedArray()) { _, chosen -> pages[chosen].second() }
            setPositiveButton(R.string.close, null)
        }
    }

    private fun choose(title: Int, names: List<String>, now: Int, save: (Int) -> Unit) {
        show(title) {
            setSingleChoiceItems(names.toTypedArray(), now) { box, chosen ->
                save(chosen)
                box.dismiss()
                recreate()
            }
        }
    }

    private fun askForget() = ask(R.string.forget, R.string.ask_forget, R.color.stop) {
        Vault(this).forget()
        Work.clear()
    }

    private fun openAbout() {
        show(R.string.about) {
            setMessage(getString(R.string.about_text, isolated(BuildConfig.VERSION_NAME), isolated(Updates.PAGE)))
            setPositiveButton(R.string.open) { _, _ ->
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(Updates.PAGE)))
                } catch (e: ActivityNotFoundException) {
                    copy(Updates.PAGE) // no browser on this phone
                }
            }
            setNeutralButton(R.string.copy_link) { _, _ -> copy(Updates.PAGE) }
            setNegativeButton(R.string.close, null)
        }
    }
}
