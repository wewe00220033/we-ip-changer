package weip.app

import android.app.TimePickerDialog
import android.os.Bundle
import android.text.SpannableStringBuilder
import android.text.Spanned
import android.text.style.ForegroundColorSpan
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import java.time.Duration
import java.time.LocalDateTime
import java.util.Locale
import weip.AppError
import weip.Book
import weip.Daily
import weip.GuestWifi
import weip.Home
import weip.HomeDns
import weip.LONGEST
import weip.MAX_CUT
import weip.Message
import weip.NameAt
import weip.Protective
import weip.Row
import weip.Text
import weip.clockText
import weip.edit
import weip.endOf
import weip.oneDevice
import weip.signalText
import weip.unmarked
import weip.wrongLength

/** Everyone at home. What the buttons do to the router is in `Control`. */
class DevicesActivity : Screen() {
    private val books by lazy { Shelf(this) }

    private val next = Runnable { lookAgain() }
    private var touched = false
    private var late = false // there is something new to draw

    /** Where a time is being chosen. */
    var clock: TimePickerDialog? = null
        private set

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        setTitle(R.string.devices)
        setContentView(R.layout.devices)
        onClick(R.id.back) { finish() }
        onClick(R.id.refresh) { Work.devices(this) { look() } }
        onClick(R.id.live) { switchLive() }
        onClick(R.id.add) { openAdd() }
        onClick(R.id.filter) { openFilters() }
        onClick(R.id.own_copy_ip) { copy(Work.home?.here ?: return@onClick) }
        onClick(R.id.own_copy_mac) { copy(Work.home?.own?.device?.key ?: return@onClick) }
        onClick(R.id.usage) { Work.home?.let(::openUsage) }
        onClick(R.id.know_them) { edit { it.greet() } }
        onClick(R.id.cut_others) { if (othersCut) restoreHome() else cutHome(all = false) }
        onClick(R.id.cut_all) { if (Work.home?.allCut == true) restoreHome() else cutHome(all = true) }
        onClick(R.id.restore_all) { Work.devices(this, Text.DONE_RESTORED_ALL) { restoreAll() } }
        onClick(R.id.wifi_mode) { if (Work.home?.wifiOff.isNullOrEmpty()) openWifi() else closeWifi() }
        onClick(R.id.guest_wifi) { Work.ask(this) { guestWifi() } }
        onClick(R.id.home_dns) { Work.ask(this) { homeDns() } }
        if (state == null) Work.devices(this) { look() } // not again when the phone was only turned
    }

    override fun onStop() {
        window.decorView.removeCallbacks(next)
        Work.leaveAlone()
        touched = false
        super.onStop()
    }

    override fun onDestroy() {
        clock?.dismiss()
        super.onDestroy()
    }

    // --- by itself -------------------------------------------------------------------------

    private val live get() = settings.live && !Work.halted

    private fun switchLive() {
        settings.live = !live
        Work.goOn()
        if (live) Work.follow(this) else Work.leaveAlone()
        draw()
    }

    /** What nobody pressed a button for: the whole list again, or only the second count. It never
     * happens while something is done, and not after the screen was left. */
    private fun lookSoon() {
        window.decorView.removeCallbacks(next)
        if (Work.busy || Work.measuring || Work.home == null) return
        val pause = when {
            live && Work.uncounted -> minOf(Work.nextCount, settings.liveSeconds)
            live -> settings.liveSeconds
            Work.uncounted -> Work.nextCount
            else -> return
        }
        window.decorView.postDelayed(next, maxOf(Work.restLeft(pause), if (asked) 2000 else 0))
    }

    private val asked get() = dialog?.isShowing == true || clock?.isShowing == true

    private fun lookAgain() = when {
        live && !asked -> Work.follow(this) // a question is about the list as it was
        Work.uncounted -> Work.count(this)
        else -> lookSoon()
    }

    /** A line under a finger stays where it is until the finger is gone. */
    override fun dispatchTouchEvent(event: MotionEvent): Boolean {
        touched = event.actionMasked != MotionEvent.ACTION_UP && event.actionMasked != MotionEvent.ACTION_CANCEL
        val taken = super.dispatchTouchEvent(event)
        if (!touched && late) window.decorView.post { draw() } // after the tap has done its work
        return taken
    }

    // --- the list ------------------------------------------------------------------------

    override fun draw() {
        late = touched && !Work.busy
        if (late) return lookSoon()
        val home = Work.home
        val result = Work.homeResult
        label(R.id.headline).run {
            val said = if (Work.busy) getString(R.string.working) else result?.let { words(it.message) }.orEmpty()
            if (text.toString() != said) text = said // a screen reader reads it out every time
            setTextColor(getColor(colour(if (Work.busy) null else result?.tone)))
        }
        label(R.id.notes).run {
            text = home?.let(::notes)
            visibility = if (text.isEmpty()) View.GONE else View.VISIBLE
        }
        label(R.id.traffic).run {
            // It has its place from the beginning, so the list does not move under a finger later.
            text = home?.let(::trafficNow) ?: if (Work.uncounted || Work.measuring) getString(R.string.usage_soon) else null
            visibility = if (home?.usage == null) View.GONE else View.VISIBLE
        }
        findViewById<CheckBox>(R.id.live).run {
            text = getString(R.string.live, often(settings.liveSeconds))
            isChecked = live
        }
        label(R.id.fresh).text = when {
            Work.unanswered && live -> getString(R.string.live_waits)
            else -> Work.looked?.let { getString(R.string.live_at, isolated(String.format(Locale.ROOT, "%tT", it))) }.orEmpty()
        }
        findViewById<View>(R.id.progress).visibility = if (Work.busy) View.VISIBLE else View.INVISIBLE
        findViewById<View>(R.id.know_them).visibility = if (home?.strangers.isNullOrEmpty()) View.GONE else View.VISIBLE
        for (id in listOf(R.id.refresh, R.id.know_them)) enable(id, !Work.busy)
        val whenListed = listOf(R.id.add, R.id.filter, R.id.usage, R.id.cut_others, R.id.cut_all, R.id.wifi_mode, R.id.guest_wifi, R.id.home_dns)
        for (id in whenListed) enable(id, home != null && !Work.busy)
        enable(R.id.restore_all, home?.rows.orEmpty().any { it.cut != null } && !Work.busy)
        toggle(R.id.cut_others, othersCut, R.string.cut_others, R.string.restore_others)
        toggle(R.id.cut_all, home?.allCut == true, R.string.cut_all, R.string.restore_everyone)
        findViewById<View>(R.id.wifi_mode).visibility = if (home?.hasList == true) View.VISIBLE else View.GONE
        toggle(R.id.wifi_mode, home?.wifiOff.orEmpty().isNotEmpty(), R.string.open_wifi, R.string.only_listed)
        showOwn(home)
        val filter = Filter.of(settings.devicesShown)
        label(R.id.filter).text = getString(R.string.showing, getString(filter.label), count(home, filter))
        val list = findViewById<LinearLayout>(R.id.list)
        list.removeAllViews()
        val people = home?.people.orEmpty().filter { it.any(filter.takes) }
        for (rows in people) list.addView(card(home!!, rows))
        findViewById<View>(R.id.empty).visibility = if (home != null && people.isEmpty()) View.VISIBLE else View.GONE
        keepScreenOn()
        lookSoon()
        if (!Work.busy) {
            val answer = Work.answer
            Work.answer = null
            if (answer is GuestWifi) openGuestWifi(answer)
            if (answer is HomeDns) openDns(answer)
        }
    }

    /** This phone, above the list. What the router does not say about it is not guessed. */
    private fun showOwn(home: Home?) {
        findViewById<View>(R.id.own).visibility = if (home == null) View.GONE else View.VISIBLE
        val row = home?.own
        label(R.id.own_title).sign(R.drawable.sign_me, getColor(R.color.own_band))
        fun say(id: Int, words: String?) = label(id).run {
            text = words
            visibility = if (words == null) View.GONE else View.VISIBLE
        }
        say(R.id.own_name, row?.let { listOfNotNull(isolated(it.name), link(it)?.words).joinToString(" · ") })
        say(R.id.own_note, if (row != null) null else getString(if (home?.here == null) R.string.own_unknown else R.string.own_unlisted))
        say(R.id.own_ip, home?.here?.let { "IP: ${isolated(it)}" })
        say(R.id.own_mac, row?.let { "MAC: ${isolated(it.device.key)}" })
        enable(R.id.own_copy_ip, home?.here != null)
        enable(R.id.own_copy_mac, row != null)
    }

    /** The home is cut, but not this phone. */
    private val othersCut get() = Work.home?.run { cut != null && !allCut } == true

    /** The same button cuts and restores. */
    private fun toggle(id: Int, isCut: Boolean, cut: Int, restore: Int) = findViewById<Button>(id).run {
        setText(if (isCut) restore else cut)
        backgroundTintList = getColorStateList(if (isCut) R.color.main else R.color.stop)
    }

    private fun count(home: Home?, filter: Filter) = isolated(home?.rows.orEmpty().count(filter.takes).toString())

    private fun notes(home: Home): String {
        val until = home.cut?.let(home::end)
        val all = home.allCut
        val cut = when {
            home.cut == null -> null
            until == null -> getString(if (all) R.string.all_cut_open else R.string.others_cut_open)
            else -> getString(if (all) R.string.all_cut_until else R.string.others_cut_until, moment(until))
        }
        fun about(names: List<String>, words: Int) =
            if (names.isEmpty()) null else getString(words, names.joinToString(getString(R.string.comma)) { isolated(it) })
        val wifi = when {
            home.wifiOff.isNotEmpty() -> wifiIsOpen(home.wifiUntil)
            home.wifiBlocks -> getString(R.string.wifi_blocks)
            else -> null
        }
        val hints = home.perhapsKnown.map { (name, other) -> getString(R.string.perhaps_known, isolated(name), isolated(other)) }
        val news = listOfNotNull(about(home.strangers, R.string.strangers)) + hints
        val rest = listOfNotNull(wifi, cut, about(home.outside, R.string.device_joined), about(home.leftOut, R.string.device_left_out))
        return (news + rest).joinToString("\n")
    }

    /** A person with everything they have, or a single device. */
    private fun card(home: Home, rows: List<Row>): View {
        val card = layoutInflater.inflate(R.layout.person, findViewById(R.id.list), false) as LinearLayout
        val own = rows.any { it.mine }
        if (own || rows.size > 1) {
            card.setBackgroundResource(if (own) R.drawable.card_own else R.drawable.card_person)
            card.clipToOutline = true // the corners stay round
            card.setPaddingRelative((6 * resources.displayMetrics.density).toInt(), 0, 0, 0)
        }
        if (rows.size > 1) {
            val cut = rows.count { it.cut != null }
            val state = when {
                cut == rows.size && rows.map { it.cut }.distinct().size == 1 -> states(home, rows.first()).first()
                cut > 0 -> Pill(getString(R.string.person_partly_cut, "$cut", "${rows.size}"), Look.CUT)
                rows.all { it.resting } && rows.map { it.daily }.distinct().size == 1 -> states(home, rows.first()).first()
                rows.any { it.guest != null } -> states(home, rows.first { it.guest != null }).first()
                rows.any { it.guarded } -> Pill(getString(R.string.device_protected), Look.SAFE)
                else -> null
            }
            // Only what is the same for all: the rest is on their own lines.
            val hours = rows.first().takeIf { one -> rows.all { it.daily == one.daily && !it.resting } }?.let { hours(home, it) }
            val links = rows.filter { it.device.active }.mapNotNull(::link).distinctBy { it.words }
                .ifEmpty { listOf(if (rows.any { it.device.active }) online() else away()) }
            val uses = if (rows.any { home.traffic(it)?.busy == true }) listOf(busy()) else rows.mapNotNull { sharedWay(home, it) }.distinct().map(::shared)
            val online = uses + links
            val name = getString(R.string.person_line, isolated(rows.first().name), "${rows.size}")
            val mine = if (own) Pill(getString(R.string.device_mine), Look.OWN) else null
            val head = line(card, name, "", hints(home.glance(rows)), listOfNotNull(mine, state) + online + listOfNotNull(hours), colour(rows)) { open(home, rows) }
            head.setBackgroundColor(getColor(if (own) R.color.own_head else R.color.person_head))
            head.findViewById<TextView>(R.id.name).run { if (own) signMe() else sign(R.drawable.sign_person, currentTextColor) }
            card.addView(head)
        }
        for (row in rows) {
            val inside = rows.size > 1
            val name = if (inside) "•  " + isolated(row.device.name.ifEmpty { row.device.key }) else isolated(row.name)
            val details = listOf(isolated(row.device.ip), isolated(row.device.key).takeIf { row.name != row.device.key })
                .filterNot { it.isNullOrEmpty() || it == isolated("") }.joinToString("  ")
            val one = line(card, name, details, hints(home.glance(row)), states(home, row), colour(listOf(row))) { open(home, listOf(row)) }
            if (row.mine) one.findViewById<TextView>(R.id.name).signMe()
            if (row.mine && !inside) one.setBackgroundColor(getColor(R.color.own_head))
            card.addView(one)
        }
        return card
    }

    private fun TextView.signMe() = sign(R.drawable.sign_me, getColor(R.color.own_band))

    private fun line(card: ViewGroup, name: String, details: String, last: List<Pill>, state: List<Pill>, colour: Int, action: () -> Unit): View =
        layoutInflater.inflate(R.layout.device, card, false).apply {
            findViewById<TextView>(R.id.name).run {
                text = name
                setTextColor(getColor(colour))
            }
            findViewById<TextView>(R.id.details).run {
                text = details
                visibility = if (details.isEmpty()) View.GONE else View.VISIBLE
            }
            findViewById<Pills>(R.id.last).show(last)
            findViewById<Pills>(R.id.state).show(state)
            isEnabled = !Work.busy
            setOnClickListener { action() }
        }

    /** Of a name: the pills have the colours. */
    private fun colour(rows: List<Row>) = if (rows.none { it.device.active }) R.color.dim else R.color.text

    private fun link(row: Row) = when {
        row.device.wifi -> Pill(getString(R.string.via_wifi), Look.WIFI, R.drawable.sign_wifi)
        row.device.port.isNotEmpty() -> Pill(getString(R.string.via_cable, isolated(row.device.port)), Look.CABLE, R.drawable.sign_cable)
        else -> null
    }

    private fun online(words: Int = R.string.device_online) = Pill(getString(words), Look.ON, R.drawable.sign_online)

    private fun busy() = Pill(getString(R.string.device_busy), Look.BUSY, R.drawable.sign_busy)

    private fun shared(way: String) = Pill(getString(R.string.device_shared, way), Look.SHARED, R.drawable.sign_busy)

    /** That it is online, and more where that is known. */
    private fun active(home: Home, row: Row) = when (home.traffic(row)?.busy) {
        true -> busy()
        false -> online(R.string.device_quiet)
        null -> sharedWay(home, row)?.let(::shared) ?: online()
    }

    private fun away() = Pill(getString(R.string.device_away), Look.AWAY)

    private fun hours(home: Home, row: Row) = home.hours(row)?.let {
        val (words, look) = if (row.resting) R.string.device_resting to Look.REST else R.string.device_daily to Look.HOURS
        Pill(getString(words, isolated(clockText(it.start)), isolated(clockText(it.end))), look)
    }

    /** What there is to say about a device, the most important first. */
    private fun states(home: Home, row: Row): List<Pill> {
        fun said(words: Int, look: Look, condition: Boolean) = if (condition) Pill(getString(words), look) else null
        val cut = row.cut?.let { rule -> home.end(rule)?.let { getString(R.string.device_cut_until, moment(it)) } ?: getString(R.string.device_cut_open) }
        val hours = hours(home, row)
        val offline = cut != null || row.resting
        return listOfNotNull(
            cut?.let { Pill(it, Look.CUT) },
            hours.takeIf { row.resting },
            row.guest?.let(home::end)?.let { Pill(getString(R.string.device_guest, moment(it)), Look.NOTICE) },
            said(R.string.device_mine, Look.OWN, row.mine),
            said(R.string.device_protected, Look.SAFE, row.guardedItself),
            said(R.string.device_new, Look.NOTICE, row.new),
            row.otherRule?.let { Pill(getString(R.string.device_rule, isolated(it)), Look.NOTICE) },
            active(home, row).takeIf { row.device.active && !offline },
            away().takeIf { !row.device.active },
            link(row)?.takeIf { row.device.active }?.run {
                Pill(listOfNotNull(words, row.device.signal?.let(::signalText)).joinToString(" "), look, sign)
            },
            hours.takeIf { !row.resting },
            said(R.string.device_made_up, Look.HINT, row.device.madeUpMac),
            said(R.string.device_wifi_out, Look.NOTICE, home.wifiOff.isEmpty() && home.letsIn(row.device.key) == false && row.device.port.isEmpty()),
            said(R.string.device_not_listed, Look.NOTICE, row in home.shutOut),
        )
    }

    private fun openUsage(home: Home) = menu(getString(R.string.usage), coloured(*usageFacts(home).toTypedArray()), listOf(Choice(getString(R.string.close))))

    private fun openFilters() = menu(
        getString(R.string.show_which), "",
        Filter.entries.map { filter ->
            val name = getString(R.string.filter_count, getString(filter.label), count(Work.home, filter))
            Choice(name, if (filter == Filter.of(settings.devicesShown)) R.color.main else R.color.plain) {
                settings.devicesShown = filter.name
                draw()
            }
        },
    )

    // --- one person or device ---------------------------------------------------------------

    /** `rows` is a whole person, or one of their devices. */
    private fun open(home: Home, rows: List<Row>) {
        val row = rows.first()
        val mates = home.mates(row)
        val whole = rows.size == mates.size
        val title = if (whole) row.name else row.device.name.ifEmpty { row.device.key }
        val target = Target(home, rows, title)
        val choices = mutableListOf<Choice>()
        if (rows.any { it.cut == null }) choices += Choice(getString(R.string.cut), R.color.stop) { cut(target) }
        if (rows.any { it.cut != null }) choices += Choice(getString(R.string.restore), R.color.main) { restore(target) }
        choices += if (rows.any { it.guest != null }) {
            Choice(getString(R.string.guest_end)) { restoreNow(rows) }
        } else {
            Choice(getString(R.string.guest)) { guest(target) }
        }
        choices += Choice(getString(R.string.timeline)) { openTimeline(home, rows, title) }
        choices += Choice(getString(R.string.daily), half = true) { daily(target) }
        choices += Choice(getString(R.string.rename), half = true) { openRename(home, row) }
        choices += Choice(getString(R.string.same_person), half = true) { openLink(home, row) }
        if (!whole) choices += Choice(getString(R.string.unlink), half = true) { edit(send = true) { it.rename(listOf(row.device.key), "") } }
        val on = rows.none { it.guardedItself }
        choices += Choice(getString(if (on) R.string.protect else R.string.unprotect), half = true) {
            edit { it.protect(rows.map { one -> one.device.key }, on) }
        }
        if (home.hasList) {
            val inside = rows.all { home.letsIn(it.device.key) == true }
            choices += Choice(getString(if (inside) R.string.wifi_off else R.string.wifi_on), half = true) { wifi(rows, title, !inside) }
        }
        if (rows.size == 1) {
            if (row.device.ip.isNotEmpty()) choices += Choice(getString(R.string.copy_ip), half = true) { copy(row.device.ip) }
            choices += Choice(getString(R.string.copy_mac), half = true) { copy(row.device.key) }
        }
        choices += Choice(getString(R.string.forget_device), half = true) { forget(home, rows, title) }
        choices += Choice(getString(R.string.close), half = true)
        menu(isolated(title), about(home, rows), choices)
    }

    /** When each of these devices was here, in one long text to read and copy. */
    private fun openTimeline(home: Home, rows: List<Row>, title: String) {
        val text = coloured(*rows.flatMap { timeline(home, it) }.toTypedArray(), between = "\n")
        val choices = listOf(Choice(getString(R.string.copy_text), half = true) { copy(unmarked(text.toString())) }, Choice(getString(R.string.close), half = true))
        menu(getString(R.string.timeline_of, isolated(title)), text, choices)
    }

    private class Target(val home: Home, val rows: List<Row>, val title: String)

    private fun about(home: Home, rows: List<Row>): String {
        val nameAt = rows.mapNotNull { it.nameAt }.minOrNull()?.let {
            getString(
                when (it) {
                    NameAt.REFUSED -> R.string.name_refused
                    NameAt.RULE -> R.string.name_rule
                    NameAt.UNSEEN -> R.string.name_unseen
                    NameAt.SOON -> R.string.name_soon
                    NameAt.SHARED -> R.string.name_shared
                },
            )
        }
        if (rows.size > 1) return listOfNotNull(getString(R.string.person_note, "${rows.size}"), nameAt).joinToString("\n\n")
        val row = rows.first()
        val device = row.device
        return listOfNotNull(
            listOf(isolated(device.ip), isolated(device.key)).filter { it != isolated("") }.joinToString("\n"),
            states(home, row).joinToString(" · ") { it.words },
            activity(home, row).joinToString("\n").ifEmpty { null },
            home.hours(row)?.let { hours(it) + " " + getString(if (row.cut != null) R.string.daily_back else R.string.daily_facts) },
            getString(R.string.device_wired, isolated(device.port)).takeIf { device.wired },
            getString(R.string.device_unseen).takeIf { device.source.isEmpty() && device.port.isEmpty() },
            getString(R.string.device_mates, "${row.mates.size}").takeIf { row.mates.size > 1 },
            row.looksLike?.let { getString(R.string.device_looks_like, isolated(it)) },
            getString(R.string.device_cut_note).takeIf { row.cut != null },
            row.cut?.far?.takeIf { it.isAfter(home.clock.now) }?.let { getString(R.string.device_cut_far, moment(it.plus(home.offset))) },
            getString(R.string.device_guest_note).takeIf { row.guest != null },
            getString(R.string.device_made_up_note).takeIf { device.madeUpMac },
            when (home.letsIn(device.key)) {
                true -> getString(R.string.device_wifi_in)
                false -> getString(if (home.wifiOff.isEmpty()) R.string.device_wifi_out_note else R.string.device_wifi_out_later)
                null -> null
            },
            nameAt,
        ).joinToString("\n\n")
    }

    /** Everything that a person has, or one link: always asked when there is more than one. */
    private fun which(target: Target, title: Int, among: List<Row>, go: (List<Row>, String) -> Unit) {
        val single = target.rows.singleOrNull()
        if (among.size < 2) return go(among.ifEmpty { target.rows }, target.title)
        val name = among.first().name
        val all = getString(R.string.which_all, "${among.size}")
        val choices = mutableListOf(Choice(all, R.color.main) { go(among, getString(R.string.person_all, isolated(name), "${among.size}")) })
        for (row in if (single != null && single in among) listOf(single) else among) {
            val link = (link(row) ?: away()).words + "  " + isolated(row.device.name.ifEmpty { row.device.key })
            choices += Choice(getString(R.string.which_one, link)) { go(listOf(row), getString(R.string.person_one, isolated(name), link)) }
        }
        choices += Choice(getString(R.string.cancel))
        menu(getString(title), getString(R.string.which_note), choices)
    }

    private fun keys(rows: List<Row>) = rows.map { it.device.key }

    private fun cut(target: Target) = which(target, R.string.which_cut, target.home.mates(target.rows.first())) { rows, name ->
        val go = {
            howLong(R.string.how_long, open = true, most = LONGEST) { length ->
                val question = when {
                    length == null -> getString(R.string.ask_cut_open, isolated(name))
                    length > MAX_CUT -> getString(R.string.ask_cut_long, isolated(name), ending(length))
                    else -> getString(R.string.ask_cut_until, isolated(name), ending(length))
                }
                ask(getString(R.string.cut), question, getString(R.string.yes_cut), R.color.stop) {
                    Work.devices(this, Text.DONE_CUT, name) { cut(keys(rows), length, sure = true) }
                }
            }
        }
        if (rows.none { it.guarded }) return@which go()
        // Two more questions, so that nobody cuts their own phone by mistake.
        val sure = getString(R.string.go_on)
        ask(getString(R.string.cut), getString(R.string.ask_cut_guarded, isolated(name)), sure, R.color.stop) {
            ask(getString(R.string.cut), getString(R.string.ask_cut_guarded_again, isolated(name)), sure, R.color.stop) { go() }
        }
    }

    private fun restore(target: Target) =
        which(target, R.string.which_restore, target.home.mates(target.rows.first()).filter { it.cut != null }) { rows, _ -> restoreNow(rows) }

    private fun restoreNow(rows: List<Row>) = Work.devices(this, Text.DONE_RESTORED, rows.first().name) { restore(keys(rows)) }

    private fun guest(target: Target) {
        // A guest who comes back through the other access point would not be one.
        val rows = target.home.mates(target.rows.first())
        val name = rows.first().name
        if (rows.any { it.guarded }) return Work.tell(Message(Text.GUEST_GUARDED, name), Tone.WARN)
        howLong(R.string.how_long_guest, open = false) { length ->
            val question = getString(R.string.ask_guest, isolated(name), ending(length!!))
            ask(getString(R.string.guest), question, getString(R.string.yes_guest), R.color.main) {
                Work.devices(this, Text.DONE_GUEST, name) { welcome(keys(rows), length) }
            }
        }
    }

    // --- hours that come back every week -------------------------------------------------------

    private fun daily(target: Target) = which(target, R.string.which_daily, target.home.mates(target.rows.first())) { rows, name ->
        rows.firstOrNull { it.guest != null }?.let { return@which Work.tell(Message(Text.DAILY_GUEST, it.name), Tone.WARN) }
        askHours(name, rows.firstNotNullOfOrNull(target.home::hours), rows.any { it.device.madeUpMac }) { daily ->
            val go = {
                Work.devices(this, if (daily == null) Text.DONE_DAILY_OFF else Text.DONE_DAILY, name) { setDaily(keys(rows), daily, sure = true) }
            }
            if (daily == null || rows.none { it.guarded }) {
                go()
            } else {
                ask(getString(R.string.daily), getString(R.string.ask_cut_guarded, isolated(name)), getString(R.string.go_on), R.color.stop) { go() }
            }
        }
    }

    /** Gives null when there should be none any more. `now` is what there is already. */
    private fun askHours(name: String, now: Daily?, madeUp: Boolean, go: (Daily?) -> Unit) {
        var wanted = now ?: Daily(22 * 60, 6 * 60)
        val save = Choice(getString(R.string.save), R.color.main, half = true, stays = true) {
            if (wanted.possible) { // the button is off otherwise, and the red sentence says why
                dialog?.dismiss()
                go(wanted)
            }
        }
        val remove = Choice(getString(R.string.daily_off), R.color.stop) { go(null) }
        val choices = listOf(save, Choice(getString(R.string.cancel), half = true)) + if (now == null) emptyList() else listOf(remove)
        val column = menu(isolated(name), getString(R.string.daily_note), choices).findViewById<LinearLayout>(R.id.choices)
        val form = layoutInflater.inflate(R.layout.daily, column, false)
        column.addView(form, 1) // below the note
        val (start, end) = listOf(R.id.daily_start, R.id.daily_end).map { form.findViewById<Button>(it) }

        fun show() {
            start.text = getString(R.string.daily_from, isolated(clockText(wanted.start)))
            end.text = getString(R.string.daily_to, isolated(clockText(wanted.end)))
            form.findViewById<TextView>(R.id.daily_result).run {
                text = when {
                    wanted.possible -> hours(wanted)
                    wanted.days.none { it } -> getString(R.string.daily_no_day)
                    else -> getString(R.string.daily_midnight)
                }
                setTextColor(getColor(if (wanted.possible) R.color.good else R.color.bad))
            }
            enable(column.findViewById<View>(R.id.one), wanted.possible) // the button that saves
        }

        fun pick(minute: Int, chosen: (Int) -> Unit) {
            clock = TimePickerDialog(this, { _, hour, rest ->
                chosen(hour * 60 + rest)
                show()
            }, minute / 60, minute % 60, true).also { it.show() }
        }
        start.setOnClickListener { pick(wanted.start) { wanted = wanted.copy(start = it) } }
        end.setOnClickListener { pick(wanted.end) { wanted = wanted.copy(end = it) } }
        for ((id, hours) in USUAL) form.findViewById<Button>(id).run {
            val (from, to) = hours
            text = getString(R.string.daily_times, isolated(clockText(from * 60)), isolated(clockText(to * 60)))
            setOnClickListener {
                wanted = wanted.copy(start = from * 60, end = to * 60)
                show()
            }
        }
        val days = resources.getStringArray(R.array.days)
        val week = form.findViewById<LinearLayout>(R.id.daily_week)
        for (some in weekOrder().chunked(if (settings.textSize > 100) 2 else 3)) {
            val line = LinearLayout(this)
            for (day in some) line.addView((layoutInflater.inflate(R.layout.day, line, false) as CheckBox).apply {
                text = days[day]
                isChecked = wanted.days[day]
                setOnCheckedChangeListener { _, on ->
                    wanted = wanted.copy(days = wanted.days.mapIndexed { index, old -> if (index == day) on else old })
                    show()
                }
            })
            week.addView(line)
        }
        form.findViewById<View>(R.id.daily_random).visibility = if (madeUp) View.VISIBLE else View.GONE
        show()
    }

    // --- the guest network, and the DNS of the home ----------------------------------------------

    /** Paragraphs, each in its own colour. */
    private fun coloured(vararg parts: Pair<String, Int>, between: String = "\n\n") = SpannableStringBuilder().apply {
        for ((words, colour) in parts) {
            if (isNotEmpty()) append(between)
            append(words, ForegroundColorSpan(getColor(colour)), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
        }
    }

    private fun openGuestWifi(found: GuestWifi) {
        val weak = getString(if (found.open) R.string.guest_wifi_open else R.string.guest_wifi_weak)
        val note = coloured(
            *listOfNotNull(
                if (found.on) getString(R.string.guest_wifi_on) to R.color.good else getString(R.string.guest_wifi_off) to R.color.text,
                (weak to R.color.bad).takeIf { !found.safe },
                if (found.apart) getString(R.string.guest_wifi_apart) to R.color.good else getString(R.string.guest_wifi_together) to R.color.warn,
                getString(R.string.guest_wifi_note) to R.color.dim,
            ).toTypedArray(),
        )
        val title = getString(R.string.guest_wifi)
        fun turn(name: Int, colour: Int, question: Int, done: Text) = Choice(getString(name), colour) {
            ask(title, getString(question), getString(R.string.go_on), colour) { Work.set(this, done) { switchGuestWifi(!found.on) } }
        }
        val change = when {
            found.on -> turn(R.string.guest_wifi_turn_off, R.color.stop, R.string.ask_guest_wifi_off, Text.DONE_GUEST_WIFI_OFF)
            found.safe -> turn(R.string.guest_wifi_turn_on, R.color.main, R.string.ask_guest_wifi_on, Text.DONE_GUEST_WIFI_ON)
            else -> null
        }
        menu(title, note, listOfNotNull(change, Choice(getString(R.string.close))))
    }

    private fun name(one: Protective) = getString(
        when (one) {
            Protective.CLOUDFLARE -> R.string.dns_cloudflare
            Protective.ADGUARD -> R.string.dns_adguard
            Protective.OPENDNS -> R.string.dns_opendns
        },
    )

    private fun openDns(found: HomeDns) {
        val chosen = found.choice
        val now = when {
            chosen != null -> getString(R.string.dns_now, name(chosen)) to R.color.good
            found.automatic -> getString(R.string.dns_now_automatic) to R.color.text
            else -> getString(R.string.dns_now_other, found.servers.distinct().joinToString(" · ") { isolated(it) }) to R.color.text
        }
        val title = getString(R.string.home_dns)
        val choices = Protective.entries.filter { it != chosen }.map { one ->
            Choice(name(one), if (one == Protective.CLOUDFLARE) R.color.main else R.color.plain) {
                ask(title, getString(R.string.ask_dns, name(one)), getString(R.string.go_on), R.color.main) {
                    Work.set(this, Text.DONE_DNS, name(one)) { setHomeDns(one) }
                }
            }
        }
        val back = Choice(getString(R.string.dns_before)) {
            ask(title, getString(R.string.ask_dns_before), getString(R.string.go_on), R.color.main) {
                Work.set(this, Text.DONE_DNS_BEFORE) { setHomeDns(null) }
            }
        }
        val note = coloured(now, getString(R.string.dns_note) to R.color.dim, getString(R.string.dns_limits) to R.color.warn)
        menu(title, note, choices + listOfNotNull(back.takeIf { chosen != null }, Choice(getString(R.string.close))))
    }

    // --- the whole home ------------------------------------------------------------------------

    private fun restoreHome() = Work.devices(this, Text.DONE_RESTORED_HOME) { restoreHome() }

    /** Everyone except this phone and the protected devices, or really `all`. */
    private fun cutHome(all: Boolean) {
        val home = Work.home ?: return
        if (home.rows.none { it.mine }) return Work.tell(Message(Text.OWN_DEVICE_UNKNOWN), Tone.BAD)
        val rows = if (all) home.everyone else home.others
        if (rows.isEmpty()) return Work.tell(Message(Text.NOBODY_TO_CUT), Tone.WARN)
        howLong(R.string.how_long, open = true) { length ->
            val count = isolated("${rows.size}")
            val away = isolated("${rows.count { !it.device.active }}")
            val end = if (length == null) getString(R.string.until_restored) else getString(R.string.until, ending(length))
            val safe = home.rows.filter { it.guarded }.map { it.name }.distinct().joinToString("\n") { "• " + isolated(it) }
            val guests = rows.count { it.guest != null }
            val question = listOfNotNull(
                getString(if (all) R.string.ask_cut_all else R.string.ask_cut_others, count, away, end),
                when {
                    !all -> getString(R.string.ask_cut_others_safe, safe)
                    length == null -> getString(R.string.ask_cut_all_open)
                    else -> getString(R.string.ask_cut_all_until)
                },
                getString(R.string.ask_cut_guests, isolated("$guests")).takeIf { guests > 0 },
            ).joinToString("\n\n")
            ask(getString(if (all) R.string.cut_all else R.string.cut_others), question, getString(R.string.yes_cut), R.color.stop, hold = true) {
                Work.devices(this, if (all) Text.DONE_CUT_ALL else Text.DONE_CUT_OTHERS) { if (all) cutAll(length) else cutOthers(length) }
            }
        }
    }

    // --- how long ----------------------------------------------------------------------------

    private fun ending(length: Duration) = moment(endOf(LocalDateTime.now(), length))

    /** Null stands for "until I restore it", which is offered only if `open`. */
    private fun howLong(title: Int, open: Boolean, most: Duration = MAX_CUT, go: (Duration?) -> Unit) {
        val lengths = PRESETS + if (most > MAX_CUT) LONG else emptyList()
        val choices = lengths.map { (label, length) -> Choice(getString(label), half = true) { go(length) } }.toMutableList()
        choices += Choice(getString(R.string.length_other), half = true) { otherLength(title, most, go) }
        if (open) choices += Choice(getString(R.string.until_i_restore)) { go(null) }
        choices += Choice(getString(R.string.cancel))
        menu(getString(title), "", choices)
    }

    private fun otherLength(title: Int, most: Duration, go: (Duration?) -> Unit) {
        lateinit var form: View
        fun choice(label: Int, unit: Duration) = Choice(getString(label), stays = true) {
            val field = form.findViewById<EditText>(R.id.second)
            val number = field.text.toString().toLongOrNull() ?: 0
            // The product is only worked out for a number that cannot overflow it.
            if (number !in 1..10_000 || unit.multipliedBy(number) > most) {
                field.error = words(wrongLength(most))
            } else {
                dialog?.dismiss()
                go(unit.multipliedBy(number))
            }
        }
        form = menu(
            getString(title), getString(R.string.length_note),
            listOf(
                choice(R.string.minutes, Duration.ofMinutes(1)), choice(R.string.hours, Duration.ofHours(1)),
                choice(R.string.days, Duration.ofDays(1)), Choice(getString(R.string.cancel)),
            ),
        )
        form.field(R.id.second_label, R.id.second, R.string.length_number).inputType = android.text.InputType.TYPE_CLASS_NUMBER
    }

    private fun View.field(label: Int, field: Int, words: Int): EditText {
        findViewById<TextView>(label).run {
            setText(words)
            visibility = View.VISIBLE
        }
        return findViewById<EditText>(field).apply { visibility = View.VISIBLE }
    }

    // --- names, persons and the list itself ------------------------------------------------------

    /** Changes what this phone remembers and shows it at once. A name goes to the router as well. */
    private fun edit(send: Boolean = false, change: (Book) -> Book) {
        try {
            books.edit(change)
            Work.home = Work.home?.with(books.load())
        } catch (e: AppError) {
            Work.tell(e.problem, Tone.BAD)
        }
        draw()
        if (send) Work.devices(this) { look() }
    }

    private fun openRename(home: Home, row: Row) {
        lateinit var form: View
        val save = Choice(getString(R.string.save), R.color.main, half = true) {
            val name = form.findViewById<EditText>(R.id.first).text.toString()
            edit(send = true) { it.rename(home.row(row.device.key)?.mates ?: listOf(row.device.key), name) }
        }
        form = menu(getString(R.string.rename), getString(R.string.rename_note), listOf(save, Choice(getString(R.string.cancel), half = true)))
        form.field(R.id.first_label, R.id.first, R.string.device_name).run {
            setText(if (row.named) row.name else "")
            hint = row.device.name
            setSelection(length())
        }
    }

    /** Another device of the same person, from the list or by its address. */
    private fun openLink(home: Home, row: Row) {
        val key = row.device.key
        val others = home.people.filter { it.first().device.key !in row.mates }.sortedBy { it.first().name != row.looksLike }
        val choices = others.map { rows ->
            Choice(isolated(rows.first().name)) { edit(send = true) { home.link(it, key, rows.first().device.key) } }
        }
        val typed = Choice(getString(R.string.link_typed)) {
            openAddress(R.string.same_person, R.string.device_link_note) { other -> edit(send = true) { home.link(it, key, other) } }
        }
        menu(getString(R.string.same_person), getString(R.string.device_link_note), listOf(typed) + choices + Choice(getString(R.string.cancel)))
    }

    private fun openAddress(title: Int, note: Int, go: (String) -> Unit) {
        lateinit var form: View
        val save = Choice(getString(R.string.save), R.color.main, half = true, stays = true) {
            address(form)?.let {
                dialog?.dismiss()
                go(it)
            }
        }
        form = menu(getString(title), getString(note), listOf(save, Choice(getString(R.string.cancel), half = true)))
        form.field(R.id.second_label, R.id.second, R.string.add_address)
    }

    /** The device whose address was typed, or null after saying what is wrong with it. */
    private fun address(form: View): String? {
        val field = form.findViewById<EditText>(R.id.second)
        return try {
            Work.home!!.find(field.text.toString()).takeIf(::oneDevice)
        } catch (e: AppError) {
            field.error = words(e.problem)
            null
        }
    }

    private fun openAdd() {
        val home = Work.home ?: return
        lateinit var form: View
        val save = Choice(getString(R.string.save), R.color.main, half = true, stays = true) {
            val field = form.findViewById<EditText>(R.id.first)
            val name = field.text.toString()
            if (unmarked(name).isBlank()) {
                field.error = words(Message(Text.NAME_MISSING))
            } else {
                address(form)?.let { key ->
                    dialog?.dismiss()
                    val wifi = form.findViewById<CheckBox>(R.id.check_wifi).isChecked
                    edit(send = !wifi) { it.rename(listOf(key), name) }
                    if (wifi) {
                        Work.devices(this, Text.DONE_WIFI_ON, name) {
                            allow(listOf(key), true)
                            look()
                        }
                    }
                }
            }
        }
        form = menu(getString(R.string.add_device), getString(R.string.add_note), listOf(save, Choice(getString(R.string.cancel), half = true)))
        form.field(R.id.first_label, R.id.first, R.string.device_name)
        form.field(R.id.second_label, R.id.second, R.string.add_address)
        if (home.hasList) form.findViewById<View>(R.id.check_wifi).visibility = View.VISIBLE
    }

    private fun forget(home: Home, rows: List<Row>, title: String) {
        if (rows.any { it.device.active || it.cut != null || it.guest != null || it.daily != null || it.guarded }) {
            return Work.tell(Message(Text.FORGET_NOT_NOW, title), Tone.WARN)
        }
        val name = getString(R.string.forget_device)
        ask(name, getString(R.string.ask_forget_device, isolated(title)), name, R.color.stop) {
            val listed = rows.any { home.letsIn(it.device.key) == true }
            edit(send = !listed) { it.forget(keys(rows)) }
            if (listed) wifi(rows, title, false)
        }
    }

    private fun wifi(rows: List<Row>, title: String, on: Boolean) {
        val name = getString(if (on) R.string.wifi_on else R.string.wifi_off)
        val question = getString(if (on) R.string.ask_wifi_on else R.string.ask_wifi_off, isolated(title))
        ask(name, question, name, if (on) R.color.main else R.color.stop) {
            Work.devices(this, if (on) Text.DONE_WIFI_ON else Text.DONE_WIFI_OFF, title) { allow(keys(rows), on) }
        }
    }

    /** Lets everybody with the password in, for a guest whose address is not known yet. */
    private fun openWifi() {
        askForNotices()
        howLong(R.string.how_long_wifi, open = true) { length ->
            val question = listOf(
                when (length) {
                    null -> getString(R.string.ask_open_wifi)
                    else -> getString(R.string.ask_open_wifi_until, moment(LocalDateTime.now().plus(length)))
                },
                getString(R.string.ask_open_wifi_guest),
                getString(
                    when {
                        length == null -> R.string.ask_open_wifi_no_end
                        Notices(this).allowed -> R.string.ask_open_wifi_reminder
                        else -> R.string.ask_open_wifi_silent
                    },
                ),
            ).joinToString("\n\n")
            ask(getString(R.string.open_wifi), question, getString(R.string.yes_open), R.color.stop) {
                Work.devices(this, Text.DONE_WIFI_OPEN) { openWifi(length) }
            }
        }
    }

    /** Back to the devices on the list. */
    private fun closeWifi() {
        val out = Work.home?.shutOut ?: return
        val locked = out.filter { it.guarded }.map { it.name }.distinct()
        if (locked.isNotEmpty()) return Work.tell(Message(Text.WIFI_LOCKOUT, locked.joinToString(" · ")), Tone.BAD)
        val names = out.map { it.name }.distinct().joinToString("\n") { "• " + isolated(it) }
        val question = if (names.isEmpty()) getString(R.string.ask_only_listed) else getString(R.string.ask_only_listed_out, names)
        val name = getString(R.string.only_listed)
        ask(name, question, name, R.color.main) { Work.devices(this, Text.DONE_WIFI_ONLY) { closeWifi() } }
    }

    /** Which devices the list shows. One that is cut stays visible, so that nobody forgets it. */
    private enum class Filter(val label: Int, val takes: (Row) -> Boolean) {
        ONLINE(R.string.filter_online, { it.device.active || it.cut != null || it.resting || it.mine }),
        ALL(R.string.filter_all, { true }),
        CUT(R.string.filter_cut, { it.cut != null || it.resting }),
        UNNAMED(R.string.filter_unnamed, { !it.named && !it.mine });

        companion object {
            fun of(name: String?) = entries.firstOrNull { it.name == name } ?: ONLINE
        }
    }

    private companion object {
        /** Hours that one button fills in. */
        val USUAL = listOf(R.id.usual_1 to (22 to 6), R.id.usual_2 to (23 to 7), R.id.usual_3 to (0 to 6))
        val PRESETS = listOf(
            R.string.length_5m to Duration.ofMinutes(5), R.string.length_15m to Duration.ofMinutes(15),
            R.string.length_30m to Duration.ofMinutes(30),
            R.string.length_1h to Duration.ofHours(1), R.string.length_2h to Duration.ofHours(2),
            R.string.length_6h to Duration.ofHours(6), R.string.length_12h to Duration.ofHours(12),
            R.string.length_1d to Duration.ofDays(1),
        )

        /** Only for a cut: the router cannot count so far. */
        val LONG = listOf(3L to R.string.length_3d, 7L to R.string.length_7d, 14L to R.string.length_14d, 30L to R.string.length_30d)
            .map { (days, label) -> label to Duration.ofDays(days) }
    }
}
