package weip.app

import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.ClipboardManager
import android.content.Intent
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
import java.time.LocalDate
import weip.AppError
import weip.Event
import weip.Handover
import weip.Plan
import weip.PrayerPlan
import weip.ROUTERS
import weip.Report
import weip.Updates
import weip.edit
import weip.macKey
import weip.since
import weip.take
import weip.toCsv

class MainActivity : Screen() {
    private var given: Uri? = null // names from the computer that the user has not seen yet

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
        onClick(R.id.report) { openReport() }
        // Not again when the phone was only turned, or when the app is opened from the list of recent ones.
        if (state == null && intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY == 0) given = intent.data
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        given = intent.data
    }

    override fun onStart() {
        super.onStart()
        Notices(this).clear()
        PlanAlarm.arm(this) // Android forgets it when the app was stopped by force
        Work.lookForUpdate(this)
    }

    override fun onResume() {
        super.onResume()
        given?.let {
            given = null
            return openHandover(it)
        }
        if (ChangeTile.take() && Vault(this).linked && !Work.busy) askChange()
    }

    private fun change() {
        askForNotices()
        Work.change(this)
    }

    private fun copyIp() {
        copy(Work.result?.ip ?: return)
    }

    private val app get() = "${getString(R.string.app_name)} ${BuildConfig.VERSION_NAME}"

    /** The last job as it is on the screen, without anything private. */
    private fun steps() = if (Work.result == null) emptyList() else {
        cleaner().clean("${label(R.id.headline).text}\n${label(R.id.lines).text}").trim().lines()
    }

    /** To send to someone who can help. */
    private fun copyLines() = copy((listOf(app) + steps()).joinToString("\n"))

    override fun draw() {
        val linked = Vault(this).linked
        val result = Work.result
        label(R.id.badge).run {
            setText(if (linked) R.string.linked else R.string.not_linked_badge)
            setTextColor(getColor(if (linked) R.color.good else R.color.warn))
        }
        label(R.id.wifi_open).run {
            val open = Shelf(context).wifiOpen()
            text = open?.let { wifiIsOpen(it.until) }
            visibility = if (open == null) View.GONE else View.VISIBLE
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
        val waiting = Work.waiting
        label(R.id.headline).run {
            // A screen reader would otherwise read out every second.
            accessibilityLiveRegion = if (waiting != null) View.ACCESSIBILITY_LIVE_REGION_NONE else View.ACCESSIBILITY_LIVE_REGION_POLITE
            text = when {
                waiting != null -> getString(R.string.next_try, isolated("${waiting / 60}:${"${waiting % 60}".padStart(2, '0')}"))
                Work.busy -> getString(R.string.working)
                result != null -> words(result.message)
                else -> getString(if (linked) R.string.hint_ready else R.string.hint_link)
            }
            setTextColor(getColor(colour(if (waiting != null) Tone.WARN else if (Work.busy) null else result?.tone)))
        }
        label(R.id.lines).run {
            text = Work.lines.joinToString("\n") { "• " + words(it) }
            visibility = if (text.isEmpty()) View.GONE else View.VISIBLE
        }
        findViewById<View>(R.id.copy_lines).visibility = if (Work.lines.isEmpty() || Work.busy) View.GONE else View.VISIBLE
        findViewById<View>(R.id.progress).visibility = if (Work.busy) View.VISIBLE else View.INVISIBLE
        findViewById<View>(R.id.stop).visibility = if (Work.stoppable) View.VISIBLE else View.GONE
        findViewById<View>(R.id.change).visibility = if (Work.stoppable) View.GONE else View.VISIBLE
        label(R.id.devices).text = strangers().let { if (it == 0) getString(R.string.devices) else getString(R.string.devices_new, isolated("$it")) }
        for (id in listOf(R.id.change, R.id.devices, R.id.reboot)) enable(id, linked && !Work.busy)
        for (id in listOf(R.id.check, R.id.report, R.id.link, R.id.settings, R.id.update)) enable(id, !Work.busy)
        keepScreenOn()
    }

    /** How many devices nobody has seen before. */
    private fun strangers() = try {
        Shelf(this).load().fresh.size
    } catch (e: AppError) {
        0 // the list of devices says what is wrong
    }

    // --- dialogs -----------------------------------------------------------------------

    private fun askChange() {
        if (settings.askChange) ask(R.string.change, R.string.ask_change, R.color.main) { change() } else change()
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
        val usual = host.text.toString()
        Work.locate(this, usual) { other ->
            if (!box.isShowing || host.text.toString() != usual) return@locate
            form.findViewById<TextView>(R.id.elsewhere).run {
                text = getString(R.string.router_elsewhere, isolated(usual), isolated(other))
                visibility = View.VISIBLE
            }
            form.findViewById<Button>(R.id.use_address).run {
                text = getString(R.string.use_address, isolated(other))
                visibility = View.VISIBLE
                setOnClickListener {
                    host.setText(other)
                    visibility = View.GONE
                    form.findViewById<View>(R.id.elsewhere).visibility = View.GONE
                }
            }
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

    /** The names and protected devices from the computer, kept only after a yes. */
    private fun openHandover(link: Uri) {
        val books = Shelf(this)
        val (gift, news) = try {
            Handover.of(if (link.isHierarchical) link.getQueryParameter("book") else null).let { it to it.news(books.load()) }
        } catch (e: AppError) {
            return tell(R.string.handover, words(e.problem))
        }
        val agendas = PlanShelf(this)
        val (more, less) = agendas.load().news(gift, System.currentTimeMillis() / 1000)
        val shelf = PrayerShelf(this)
        val seconds = System.currentTimeMillis() / 1000
        val here = shelf.load().tidy(seconds)
        val there = try {
            gift.prayers?.let { here.merge(it, prefer = true).tidy(seconds) } ?: here
        } catch (e: AppError) {
            return tell(R.string.handover, words(e.problem))
        }
        val prayers = here.news(there)
        // Asked about even when nothing else is new: from then on the two talk by themselves.
        val pair = gift.from?.takeIf { gift.key != null && settings.prayerComputer?.same(it, gift.key!!) != true }
        settings.computer = gift.from ?: settings.computer
        if (news.isEmpty && more.isEmpty() && less.isEmpty() && prayers.isEmpty && pair == null) {
            try {
                agendas.edit { it.take(gift, System.currentTimeMillis() / 1000) } // what the computer has dealt with
            } catch (e: AppError) {
                return tell(R.string.handover, words(e.problem))
            }
            return handedOver(gift, getString(R.string.handover_same))
        }
        fun listed(words: Int, names: List<String>) =
            if (names.isEmpty()) null else getString(words, names.joinToString(getString(R.string.comma)))
        val names = books.load().names + gift.names
        fun plans(words: Int, all: List<Plan>) = if (all.isEmpty()) null else getString(
            words,
            all.joinToString("\n") { plan ->
                "• " + getString(R.string.handover_plan, plan.keys.map { isolated(names[it] ?: it) }.distinct().joinToString(getString(R.string.comma)), describe(plan))
            },
        )
        fun cuts(words: Int, all: List<PrayerPlan>) = if (all.isEmpty()) null else getString(
            words, all.joinToString("\n") { "• " + getString(R.string.handover_plan, whom(it, names), rules(it)) + if (it.enabled) "" else " " + getString(R.string.prayer_off) },
        )
        val note = listOfNotNull(
            listed(R.string.handover_named, news.named.map(::isolated)),
            listed(R.string.handover_renamed, news.renamed.map { (old, new) -> getString(R.string.handover_one, isolated(old), isolated(new)) }),
            listed(R.string.handover_guarded, news.guarded.map { if (macKey(it) == it) getString(R.string.handover_unnamed, isolated(it)) else isolated(it) }),
            listed(R.string.handover_hubs, news.hubs.map(::isolated)),
            plans(R.string.handover_plans, more),
            plans(R.string.handover_stopped, less),
            cuts(R.string.handover_prayers, prayers.more),
            cuts(R.string.handover_prayers_gone, prayers.less),
            if (prayers.place) getString(R.string.prayer_news_place) else null,
            if (prayers.marks) getString(R.string.prayer_news_marks) else null,
            pair?.let { getString(R.string.handover_computer, isolated(it.removePrefix("http://"))) },
            getString(if (more.isEmpty() && prayers.more.isEmpty()) R.string.handover_note else R.string.handover_note_plans),
        ).joinToString("\n\n")
        val save = Choice(getString(R.string.save), R.color.main, half = true) {
            val done = try {
                agendas.edit { it.take(gift, System.currentTimeMillis() / 1000) }
                books.edit { it.take(gift) }
                Work.home = Work.home?.with(books.load())
                gift.prayers?.let { given -> shelf.edit(seconds) { it.merge(given, prefer = true) } }
                if (pair != null) settings.share(pair, gift.key)
                getString(R.string.handover_done)
            } catch (e: AppError) {
                words(e.problem)
            }
            draw()
            handedOver(gift, done)
            if (more.isNotEmpty() || prayers.more.isNotEmpty()) askForNotices()
            if (pair != null || !prayers.isEmpty) Work.plans(this, hand = true)
        }
        menu(getString(R.string.handover), note, listOf(save, Choice(getString(R.string.cancel), half = true)))
    }

    /** The computer can have the plans of this phone too, when it lacks something. */
    private fun handedOver(gift: Handover, words: String) {
        val agenda = PlanShelf(this).load()
        val there = gift.plans.map { it.id }.toSet()
        val lacks = agenda.plans.any { it.id !in there } || agenda.stopped.any { it in there }
        val back = gift.from?.takeIf { lacks }?.let { from -> Choice(getString(R.string.plans_send), R.color.main) { sendPlans(from) } }
        menu(getString(R.string.handover), words, listOfNotNull(back, Choice(getString(R.string.close))))
    }

    private fun tell(title: Int, words: String) {
        menu(getString(title), words, listOf(Choice(getString(R.string.close))))
    }

    /** A report for GitHub that the user reads, completes and sends themselves. */
    private fun openReport() {
        val body = Report.body(getString(R.string.report_question), app, "Android ${Build.VERSION.RELEASE}", steps())
        menu(
            getString(R.string.report), "${getString(R.string.report_note)}\n\n$body",
            listOf(
                Choice(getString(R.string.open_github), R.color.main) { browse(Report.link(getString(R.string.report_title), body)) },
                Choice(getString(R.string.copy_text), half = true) { copy(body) },
                Choice(getString(R.string.close), half = true),
            ),
        )
    }

    // --- the history ---------------------------------------------------------------------

    private var period = 0 // the last so many days, or 0 for all

    private fun events() = History(this).read().since(period, LocalDate.now())

    private fun label(event: Event) = getString(if (event.changed) R.string.event_changed else R.string.event_unchanged)

    private fun nameOf(days: Int) = when (days) {
        0 -> getString(R.string.period_all)
        1 -> getString(R.string.period_today)
        else -> getString(R.string.period_days, "$days")
    }

    private fun openHistory() {
        val events = events()
        val words = events.joinToString("\n\n") { event ->
            listOfNotNull(
                isolated(event.time), label(event),
                if (event.after != null && event.after != event.before) isolated("${event.before} → ${event.after}") else isolated(event.before),
                tries(event).takeIf { event.tries.isNotEmpty() },
            ).joinToString("\n")
        }
        val form = layoutInflater.inflate(R.layout.history, null)
        val box = show(R.string.history) { setView(form) }
        fun button(id: Int, on: Boolean = events.isNotEmpty(), action: () -> Unit) = form.findViewById<Button>(id).run {
            isEnabled = on
            alpha = if (on) 1f else 0.45f
            setOnClickListener { action() }
        }
        val changed = events.count { it.changed }
        form.findViewById<TextView>(R.id.totals).text =
            getString(R.string.history_totals, "${events.size}", "$changed", "${events.size - changed}")
        form.findViewById<TextView>(R.id.events).text =
            words.ifEmpty { getString(if (period == 0) R.string.history_empty else R.string.history_empty_period) }
        form.findViewById<Button>(R.id.period).text = getString(R.string.period, nameOf(period))
        button(R.id.period, true) { openPeriods() }
        button(R.id.copy_clean) { copy(cleaner().clean(words)) }
        button(R.id.save_csv) { chooseFile() }
        button(R.id.clear, History(this).read().isNotEmpty()) { askClearHistory() }
        button(R.id.close, true) { box.dismiss() }
    }

    private fun openPeriods() = menu(
        getString(R.string.period_title), "",
        PERIODS.map { days ->
            Choice(nameOf(days), if (days == period) R.color.main else R.color.plain) {
                period = days
                openHistory()
            }
        },
    )

    /** Android's own window asks where to save it, so the app needs no permission. */
    private fun chooseFile() {
        val file = Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
            .setType("text/csv").putExtra(Intent.EXTRA_TITLE, "we-ip-history.csv")
        try {
            @Suppress("DEPRECATION")
            startActivityForResult(file, CSV)
        } catch (e: ActivityNotFoundException) {
            show(R.string.save_csv) { setMessage(R.string.csv_failed); setPositiveButton(R.string.close, null) }
        }
    }

    @Deprecated("The plain way of Android, without another library")
    override fun onActivityResult(request: Int, answer: Int, data: Intent?) {
        super.onActivityResult(request, answer, data)
        if (request == CSV && answer == RESULT_OK) data?.data?.let(::saveCsv)
    }

    fun saveCsv(target: Uri) {
        val saved = try {
            contentResolver.openOutputStream(target, "wt")!!.use { it.write(events().toCsv(::label).toByteArray()) }
            true
        } catch (e: Exception) { // each app that offers files fails in its own way
            false
        }
        show(R.string.save_csv) {
            setMessage(if (saved) R.string.csv_saved else R.string.csv_failed)
            setPositiveButton(R.string.close, null)
        }
    }

    private fun askClearHistory() =
        ask(R.string.clear_history, R.string.ask_clear_history, R.color.stop, hold = true) { History(this).clear() }

    private fun askReboot() = ask(R.string.reboot, R.string.ask_reboot, R.color.stop, hold = true) { Work.reboot(this) }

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
            getString(R.string.theme, getString(settings.look.label)) to {
                val looks = Theme.entries
                choose(R.string.theme_title, looks.map { getString(it.label) }, looks.indexOf(settings.look)) { settings.look = looks[it] }
            },
            getString(R.string.live_setting, if (settings.live) often(settings.liveSeconds) else getString(R.string.live_off)) to {
                val seconds = Settings.LIVE_SECONDS
                val names = listOf(getString(R.string.live_off)) + seconds.map(::often)
                choose(R.string.live_title, names, if (settings.live) seconds.indexOf(settings.liveSeconds) + 1 else 0) {
                    settings.live = it > 0
                    if (it > 0) settings.liveSeconds = seconds[it - 1]
                }
            },
            getString(R.string.attempts, settings.attempts.toString()) to {
                val numbers = Settings.ATTEMPTS
                choose(R.string.attempts_title, numbers.map { "$it" }, numbers.indexOf(settings.attempts)) {
                    settings.attempts = numbers[it]
                }
            },
            getString(R.string.history_days, daysKept(settings.historyDays)) to {
                val days = Settings.HISTORY_DAYS
                choose(R.string.history_days_title, days.map(::daysKept), days.indexOf(settings.historyDays)) {
                    settings.historyDays = days[it]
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

    private fun daysKept(days: Int) = if (days == 0) getString(R.string.no_limit) else getString(R.string.number_of_days, "$days")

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
            setPositiveButton(R.string.open) { _, _ -> browse(Updates.PAGE) }
            setNeutralButton(R.string.copy_link) { _, _ -> copy(Updates.PAGE) }
            setNegativeButton(R.string.close, null)
        }
    }

    private companion object {
        const val CSV = 1
        val PERIODS = listOf(0, 1, 7, 30)
    }
}
