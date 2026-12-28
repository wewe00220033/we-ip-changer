package weip.app

import android.app.DatePickerDialog
import android.os.Bundle
import android.view.View
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import java.time.LocalDate
import weip.AppError
import weip.FRIDAY
import weip.MOST_PRAYER_NAME
import weip.MOST_SLOTS
import weip.PRAYERS
import weip.PrayerBook
import weip.PrayerPlan
import weip.Sky
import weip.Slot
import weip.Who
import weip.clockText
import weip.id

/** Making or changing one plan: who, a usual way with one tap, or each prayer by itself. */
class PrayerEditActivity : PlanScreen() {
    /** A person, or a device. */
    private class Pick(val person: Boolean, val keys: List<String>, val name: String, val guarded: Boolean, val daily: Boolean, val madeUp: Boolean)

    private val shelf by lazy { PrayerShelf(this) }
    private val now get() = System.currentTimeMillis() / 1000
    private var picks = emptyList<Pick>()

    /** What is being made. */
    var plan = PrayerPlan()
        private set

    /** Where a day is being chosen. */
    var calendar: DatePickerDialog? = null
        private set

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        setTitle(R.string.ui_prayer)
        setContentView(R.layout.prayer_edit)
        val old = intent.getStringExtra(ID)?.let(shelf.load()::plan)
        plan = (old ?: PrayerPlan(all())).let { it.copy(slots = filled(it.slots)) }
        if (old != null) label(R.id.title).setText(R.string.ui_prayer_edit)
        picks = picks()
        onClick(R.id.who_these) { change(plan.copy(who = Who.THESE)) }
        onClick(R.id.who_others) { change(plan.copy(who = Who.OTHERS)) }
        onClick(R.id.who_all) { change(plan.copy(who = Who.ALL)) }
        onClick(R.id.each) { openEach() }
        onClick(R.id.cancel) { finish() }
        onClick(R.id.save) { save() }
        addTo(
            findViewById(R.id.ways),
            WAYS.map { (name, make) ->
                Choice(getString(name)) {
                    plan = plan.copy(slots = filled(make(this)))
                    showSlots()
                    follow()
                }
            },
        )
        showPicks()
        showSlots()
        if (old != null && WAYS.none { (_, make) -> old.slots.filter { it.on } == make(this) }) openEach()
    }

    override fun onDestroy() {
        calendar?.dismiss()
        super.onDestroy()
    }

    override fun draw() = follow()

    private fun change(new: PrayerPlan) {
        plan = new
        follow()
    }

    // --- who -----------------------------------------------------------------------------------------

    private fun picks(): List<Pick> {
        val home = Work.home
        val book = try {
            Shelf(this).load()
        } catch (e: AppError) {
            weip.Book()
        }
        val found = mutableListOf<Pick>()
        if (home != null) {
            for (rows in home.people.sortedWith(compareBy<List<weip.Row>>({ all -> all.none { it.named } }, { all -> all.none { it.device.active } }, { it.first().name.lowercase() }))) {
                fun pick(person: Boolean, some: List<weip.Row>, name: String) =
                    Pick(person, some.map { it.device.key }, name, some.any { it.guarded }, some.any { it.daily != null }, some.any { it.device.madeUpMac })
                if (rows.first().mates.size > 1) found += pick(true, rows, rows.first().name)
                for (row in rows) found += pick(false, listOf(row), if (rows.first().mates.size > 1) "${row.name} · ${row.device.name.ifEmpty { row.device.key }}" else row.name)
            }
        } else {
            for ((name, keys) in book.names.entries.groupBy({ it.value }, { it.key })) {
                val guarded = keys.any(book.guarded::contains)
                if (keys.size > 1) found += Pick(true, keys, name, guarded, false, false)
                for (key in keys) found += Pick(false, listOf(key), if (keys.size > 1) "$name · $key" else name, guarded, false, false)
            }
        }
        // Chosen before, and not here now.
        val there = found.filter { !it.person }.flatMap { it.keys }.toSet()
        for (key in plan.keys - there) found += Pick(false, listOf(key), book.names[key] ?: key, key in book.guarded, false, false)
        for (key in plan.people.filter { one -> found.none { it.person && one in it.keys } }) {
            found += Pick(true, listOf(key), book.names[key] ?: key, key in book.guarded, false, false)
        }
        return found
    }

    private fun Pick.isChosen() = if (person) keys.any(plan.people::contains) else keys.first() in plan.keys

    private fun showPicks() = findViewById<LinearLayout>(R.id.list).run {
        if (Work.home == null) addView((layoutInflater.inflate(R.layout.words, this, false) as TextView).also { it.setText(R.string.prayer_no_home) })
        for (pick in picks) addView((layoutInflater.inflate(R.layout.day, this, false) as CheckBox).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
            text = if (pick.person) getString(R.string.prayer_person, isolated(pick.name)) else isolated(pick.name)
            isChecked = pick.isChosen()
            setOnCheckedChangeListener { _, on ->
                change(
                    if (pick.person) {
                        plan.copy(people = plan.people - pick.keys.toSet() + if (on) pick.keys.take(1) else emptyList())
                    } else {
                        plan.copy(keys = plan.keys - pick.keys.toSet() + if (on) pick.keys else emptyList())
                    },
                )
            }
        })
    }

    // --- when ----------------------------------------------------------------------------------------

    /** The usual prayers are always there, and then those that the user has added. */
    private fun filled(slots: List<Slot>): List<Slot> {
        val usual = usual()
        val ids = usual.map { it.id }.toSet()
        return usual.map { one -> slots.firstOrNull { it.id == one.id } ?: one.copy(on = false) } + slots.filter { it.id !in ids }
    }

    private fun openEach() {
        findViewById<View>(R.id.each).visibility = View.GONE
        findViewById<View>(R.id.slots).visibility = View.VISIBLE
    }

    private fun set(slot: Slot) {
        plan = plan.copy(slots = plan.slots.map { if (it.id == slot.id) slot else it })
        showSlots()
        follow()
    }

    private fun showSlots() = findViewById<LinearLayout>(R.id.slots).run {
        removeAllViews()
        val book = shelf.load()
        val at = book.place.times(book.today(now)).at
        for (slot in plan.slots) {
            val line = layoutInflater.inflate(R.layout.prayer_slot, this, false)
            line.findViewById<CheckBox>(R.id.on).run {
                id = View.generateViewId()
                text = listOfNotNull(nameOf(slot), slot.anchor?.let(at::get)?.let { timeText(book.place, it) }).joinToString("  ")
                isChecked = slot.on
                setOnCheckedChangeListener { _, on -> set(slot.copy(on = on)) }
            }
            line.findViewById<Button>(R.id.details).run {
                text = shortly(slot)
                contentDescription = "${nameOf(slot)}: $text"
                visibility = if (slot.on) View.VISIBLE else View.GONE
                setOnClickListener { openSlot(slot) }
            }
            addView(line)
        }
        if (plan.slots.size < MOST_SLOTS) addTo(this, listOf(Choice(getString(R.string.ui_prayer_add)) { add() }))
    }

    private fun add() {
        val more = EXTRA.map { (name, slot) ->
            Choice(getString(name), half = true) {
                val new = slot.copy(id = "x" + PrayerBook.newId(), name = if (slot.anchor == null) "" else getString(name))
                plan = plan.copy(slots = plan.slots + new)
                showSlots()
                follow()
                openSlot(new)
            }
        }
        menu(getString(R.string.ui_prayer_add), "", more + Choice(getString(R.string.cancel)))
    }

    private fun openSlot(start: Slot) {
        var slot = start
        val own = slot.id != FRIDAY && Sky.entries.none { it.id == slot.id }
        lateinit var act: View
        val save = Choice(getString(R.string.save), R.color.main, half = true, stays = true) {
            if (wrong(slot) == null) {
                dialog?.dismiss()
                set(slot)
            }
        }
        val remove = Choice(getString(R.string.prayer_stop_delete), R.color.stop) {
            plan = plan.copy(slots = plan.slots.filter { it.id != slot.id })
            showSlots()
            follow()
        }
        val tie = Choice(getString(R.string.prayer_setting, getString(R.string.prayer_tied), slot.anchor?.let { nameOf(it) } ?: getString(R.string.prayer_clock_name))) {
            val ties = (Sky.entries + null).map { sky ->
                Choice(sky?.let { nameOf(it) } ?: getString(R.string.prayer_clock_name), chosen(sky == slot.anchor), half = true) { openSlot(slot.copy(anchor = sky, before = if (sky == null) 0 else slot.before, after = sky != null && slot.after)) }
            }
            menu(getString(R.string.prayer_tied), "", ties + Choice(getString(R.string.cancel)) { openSlot(slot) })
        }
        val menu = menu(nameOf(slot), "", listOfNotNull(tie.takeIf { own }, save, Choice(getString(R.string.cancel), half = true), remove.takeIf { own }))
        val column = menu.findViewById<LinearLayout>(R.id.choices)
        act = column.findViewById(R.id.one) // before the lines are there, which have buttons too
        val form = layoutInflater.inflate(R.layout.plan, column, false)
        column.addView(form, column.indexOfChild(act.parent as View))

        fun follow() {
            val problem = wrong(slot)
            form.findViewById<TextView>(R.id.plan_result).run {
                text = problem ?: rules(PrayerPlan(listOf(slot.copy(on = true))))
                setTextColor(getColor(if (problem == null) R.color.good else R.color.bad))
            }
            enable(act, problem == null)
        }
        fun change(new: Slot) {
            slot = new
            follow()
        }
        if (own) menu.field(R.id.first_label, R.id.first, R.string.prayer_name).run {
            filters = arrayOf(android.text.InputFilter.LengthFilter(MOST_PRAYER_NAME))
            setText(slot.name)
            addTextChangedListener(object : android.text.TextWatcher {
                override fun beforeTextChanged(text: CharSequence?, start: Int, count: Int, after: Int) {}
                override fun onTextChanged(text: CharSequence?, start: Int, before: Int, count: Int) {}
                override fun afterTextChanged(text: android.text.Editable?) = change(slot.copy(name = text.toString().trim()))
            })
        }
        val column2 = form.findViewById<LinearLayout>(R.id.plan_lines)
        Lines(column2).run {
            if (slot.anchor == null) {
                val at = layoutInflater.inflate(R.layout.action, column2, false) as Button
                fun say() { at.text = getString(R.string.prayer_slot_clock, isolated(clockText(slot.clock))) }
                say()
                at.setOnClickListener {
                    pick(slot.clock) {
                        change(slot.copy(clock = it, before = 0))
                        say()
                    }
                }
                column2.addView(at)
            } else {
                var before = slot.before >= 0
                var minutes = kotlin.math.abs(slot.before)
                fun apply() = change(slot.copy(before = if (before) minutes else -minutes))
                either(R.string.prayer_slot_begins, R.string.prayer_slot_before, R.string.prayer_slot_later, before) {
                    before = it
                    apply()
                }
                number(R.string.prayer_slot_minutes, minutes, 5, 0) {
                    minutes = it
                    apply()
                }
                either(R.string.prayer_slot_ends, R.string.prayer_slot_by_length, R.string.prayer_slot_by_adhan, !slot.after) { change(slot.copy(after = !it)) }
            }
            number(R.string.prayer_slot_minutes, slot.minutes, 5, 0) { change(slot.copy(minutes = it)) }
        }
        val last = layoutInflater.inflate(R.layout.action, column, false) as Button
        fun sayLast() { last.text = if (slot.last.isEmpty()) getString(R.string.prayer_last_none) else getString(R.string.prayer_last, dateText(slot.last)) }
        sayLast()
        last.setOnClickListener {
            pickDay(slot.last) {
                change(slot.copy(last = it))
                sayLast()
            }
        }
        column.addView(last, column.indexOfChild(form) + 1)
        if (slot.id != FRIDAY) {
            form.findViewById<View>(R.id.plan_days).visibility = View.VISIBLE
            form.findViewById<View>(R.id.plan_more).visibility = View.GONE
            week(form.findViewById(R.id.plan_week), slot.days) { change(slot.copy(days = it)) }
        }
        follow()
    }

    private fun pickDay(now: String, go: (String) -> Unit) {
        val day = if (now.isEmpty()) LocalDate.now().plusDays(30) else LocalDate.parse(now)
        calendar = DatePickerDialog(this, { _, year, month, date -> go("${LocalDate.of(year, month + 1, date)}") }, day.year, day.monthValue - 1, day.dayOfMonth).apply {
            if (now.isNotEmpty()) setButton(android.content.DialogInterface.BUTTON_NEUTRAL, getString(R.string.prayer_last_remove)) { _, _ -> go("") }
            show()
        }
    }

    /** Why this one alone cannot be, or null. */
    private fun wrong(slot: Slot) = wrong(PrayerPlan(listOf(slot.copy(on = true)), Who.OTHERS))

    private fun wrong(plan: PrayerPlan) = try {
        plan.check()
        null
    } catch (e: AppError) {
        words(e.problem)
    }

    // --- the result --------------------------------------------------------------------------------------

    private val meant get() = if (plan.who == Who.THESE) picks.filter { it.isChosen() } else picks.filter { plan.who == Who.ALL || !it.guarded }

    private fun follow() {
        for ((id, who) in listOf(R.id.who_these to Who.THESE, R.id.who_others to Who.OTHERS, R.id.who_all to Who.ALL)) {
            findViewById<View>(id).backgroundTintList = getColorStateList(chosen(plan.who == who))
        }
        findViewById<View>(R.id.list).visibility = if (plan.who == Who.THESE) View.VISIBLE else View.GONE
        val problem = wrong(plan)
        label(R.id.result).text = coloured(*(if (problem != null) listOf(problem to R.color.bad) else says()).toTypedArray())
        enable(R.id.save, problem == null)
    }

    private fun says(): List<Pair<String, Int>> {
        val now = now
        val book = shelf.load().copy(marks = emptyMap(), paused = 0)
        val trial = plan.copy(id = plan.id.ifEmpty { "new" }, enabled = true, paused = 0)
        val cuts = book.cuts(trial, now)
        val today = book.today(now)
        fun day(words: Int, date: LocalDate): Pair<String, Int> {
            val some = cuts.filter { cut -> book.place.wall(cut.start).toLocalDate().let { it == date || date == today && cut.start <= now } }
                .map { getString(R.string.prayer_preview_one, nameOf(it), timeText(book.place, it.start), timeText(book.place, it.end)) }
            return getString(words, if (some.isEmpty()) getString(R.string.prayer_preview_none) else listed(some)) to R.color.dim
        }
        val hours = meant.filter { it.daily && !it.person }.map { isolated(it.name) }
        return listOfNotNull(
            rules(plan) to R.color.text, day(R.string.prayer_preview_today, today), day(R.string.prayer_preview_tomorrow, today.plusDays(1)),
            if (cuts.any { it.start <= now } && plan.enabled) getString(R.string.prayer_starts_now) to R.color.warn else null,
            when (plan.who) {
                Who.ALL -> getString(R.string.prayer_all_note) to R.color.bad
                Who.OTHERS -> getString(R.string.prayer_others_note) to R.color.dim
                Who.THESE -> null
            },
            if (hours.isEmpty()) null else getString(R.string.prayer_hours_note, listed(hours)) to R.color.dim,
            if (plan.who == Who.THESE && meant.any { it.madeUp }) getString(R.string.device_made_up_note) to R.color.warn else null,
        )
    }

    /** Protected devices need two more answers. */
    private fun save() {
        val guarded = if (plan.who == Who.THESE) meant.filter { it.guarded }.map { isolated(it.name) } else emptyList()
        val sure = plan.who == Who.ALL || guarded.isNotEmpty()
        // One plan has either names or everyone.
        val new = if (plan.who == Who.THESE) plan.copy(sure = sure) else plan.copy(sure = sure, keys = emptyList(), people = emptyList())
        if (!sure) return keep(new)
        fun once(question: String, then: () -> Unit) = ask(getString(R.string.ui_prayer), question, getString(R.string.go_on), R.color.stop) { then() }
        val all = plan.who == Who.ALL
        once(if (all) getString(R.string.prayer_sure_all) else getString(R.string.prayer_sure_guarded, listed(guarded))) {
            once(getString(if (all) R.string.prayer_sure_all_again else R.string.prayer_sure_guarded_again)) { keep(new) }
        }
    }

    private fun keep(new: PrayerPlan) {
        val mine = Work.home?.rows.orEmpty().filter { it.mine }.map { it.device.key }
        try {
            shelf.change { it.keep(withName(new, Notices.names(this), it.plan(new.id)), System.currentTimeMillis()).with(mine) }
        } catch (e: AppError) {
            label(R.id.result).text = words(e.problem)
            return
        }
        Work.plans(this, hand = true)
        finish()
    }

    companion object {
        const val ID = "id"

        private fun all(before: Int = 10, after: Boolean = false, minutes: Int = 45) =
            PRAYERS.map { Slot(it.id, anchor = it, before = before, after = after, minutes = minutes) }

        private fun friday() = Slot(FRIDAY, before = 30, after = true, minutes = 60)

        private fun usual() = all() + friday()

        /** 30 days, because the app does not work out the calendar of the moon. */
        private fun ramadan(screen: PrayerEditActivity): List<Slot> {
            val last = "${LocalDate.now().plusDays(30)}"
            return listOf(
                Slot(Sky.MAGHRIB.id, anchor = Sky.MAGHRIB, before = 5, after = true, minutes = 30, last = last),
                Slot("taraweeh", anchor = Sky.ISHA, before = -15, minutes = 90, name = screen.getString(R.string.prayer_taraweeh), last = last),
            )
        }

        private val WAYS = listOf<Pair<Int, (PrayerEditActivity) -> List<Slot>>>(
            R.string.prayer_template_long to { _ -> all() }, R.string.prayer_template_short to { _ -> all(5, true, 25) },
            R.string.prayer_template_friday to { _ -> listOf(friday()) }, R.string.prayer_template_ramadan to ::ramadan,
        )

        private val EXTRA = listOf(
            R.string.prayer_taraweeh to Slot("", anchor = Sky.ISHA, before = -15, minutes = 90), R.string.prayer_qiyam to Slot("", anchor = Sky.FAJR, before = 60, minutes = 45),
            R.string.prayer_duha to Slot("", anchor = Sky.SUNRISE, before = -20, minutes = 30), R.string.prayer_other to Slot("", anchor = null, clock = 20 * 60, before = 0, minutes = 45),
        )
    }
}
