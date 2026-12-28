package weip.app

import android.annotation.SuppressLint
import android.app.TimePickerDialog
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS
import android.provider.Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM
import android.text.Editable
import android.text.InputType
import android.text.TextWatcher
import android.view.View
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import java.time.Duration
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.temporal.ChronoUnit
import weip.AppError
import weip.Daily
import weip.LONGEST
import weip.MAX_CUT
import weip.MOST_PERIODS
import weip.Message
import weip.Plan
import weip.PlanKind
import weip.Round
import weip.Text
import weip.clockText
import weip.edit
import weip.wrongLength

/** Every question about time: when a cut begins, how long it is, and when it comes back. */
abstract class PlanScreen : Screen() {
    protected val agendas by lazy { PlanShelf(this) }

    /** Where a time is being chosen. */
    var clock: TimePickerDialog? = null
        private set

    override fun onDestroy() {
        clock?.dismiss()
        super.onDestroy()
    }

    /** Whom it is about. */
    protected class Whom(val keys: List<String>, val name: String, val person: Boolean, val guarded: Boolean, val guest: Boolean) {
        fun plan(kind: PlanKind) = Plan(kind, keys, person, sure = guarded)
    }

    protected fun chosen(on: Boolean) = if (on) R.color.main else R.color.plain

    protected fun pick(minute: Int, chosen: (Int) -> Unit) {
        clock = TimePickerDialog(this, { _, hour, rest -> chosen(hour * 60 + rest) }, minute / 60, minute % 60, true).also { it.show() }
    }

    /** Two more questions, so that nobody cuts their own phone by mistake. */
    protected fun agreed(whom: Whom, go: () -> Unit) {
        if (!whom.guarded) return go()
        fun once(question: Int, then: () -> Unit) =
            ask(getString(R.string.cut), getString(question, isolated(whom.name)), getString(R.string.go_on), R.color.stop) { then() }
        once(R.string.ask_cut_guarded) { once(R.string.ask_cut_guarded_again, go) }
    }

    // --- how long ----------------------------------------------------------------------------

    /** Null stands for "until I restore it", which is offered only if `open`. */
    protected fun howLong(title: Int, open: Boolean, most: Duration = MAX_CUT, go: (Duration?) -> Unit) {
        menu(getString(title), "", lengths(title, open, most, go))
    }

    private fun lengths(title: Int, open: Boolean, most: Duration, go: (Duration?) -> Unit): List<Choice> {
        val all = PRESETS + if (most > MAX_CUT) LONG else emptyList()
        val choices = all.map { (label, length) -> Choice(getString(label), half = true) { go(length) } }.toMutableList()
        choices += Choice(getString(R.string.length_other), half = true) { otherLength(title, most, go) }
        if (open) choices += Choice(getString(R.string.until_i_restore)) { go(null) }
        return choices + Choice(getString(R.string.cancel))
    }

    private fun otherLength(title: Int, most: Duration, go: (Duration) -> Unit) {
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
        form.field(R.id.second_label, R.id.second, R.string.length_number).inputType = InputType.TYPE_CLASS_NUMBER
    }

    protected fun View.field(label: Int, field: Int, words: Int): EditText {
        findViewById<TextView>(label).run {
            setText(words)
            visibility = View.VISIBLE
        }
        return findViewById<EditText>(field).apply { visibility = View.VISIBLE }
    }

    // --- now or later ------------------------------------------------------------------------

    /** When a cut begins and how long it is. One that begins at once goes on with `now`. */
    protected fun askCut(whom: Whom, later: Duration = Duration.ZERO, now: (Duration?) -> Unit) {
        fun again(wait: Duration) = askCut(whom, wait, now)
        val usual = STARTS.any { it.second == later }
        val starts = STARTS.map { (label, wait) -> Choice(getString(label), chosen(wait == later), half = true) { again(wait) } }
        val other = if (usual) getString(R.string.later_other) else getString(R.string.later_at, moment(beginning(later)))
        val more = Choice(other, chosen(!usual)) { otherLength(R.string.later_title, MAX_CUT, ::again) }
        val note = if (later.isZero) getString(R.string.later_now_note) to R.color.dim else getString(R.string.later_note) to R.color.warn
        val lengths = lengths(R.string.how_long, later.isZero, if (later.isZero) LONGEST else MAX_CUT) { length ->
            if (later.isZero) now(length) else planOnce(whom, later, length!!)
        }
        menu(
            getString(R.string.cut), coloured(note, getString(R.string.later_title) to R.color.title),
            starts + more + Choice(getString(R.string.how_long), words = true) + lengths,
        )
    }

    /** Plans begin with a whole minute. */
    private fun beginning(later: Duration = Duration.ZERO) = LocalDateTime.now().plus(later).plusSeconds(59).truncatedTo(ChronoUnit.MINUTES)

    private fun seconds(moment: LocalDateTime) = moment.atZone(ZoneId.systemDefault()).toEpochSecond()

    private fun planOnce(whom: Whom, later: Duration, length: Duration) {
        val at = beginning(later)
        val question = getString(R.string.ask_cut_later, isolated(whom.name), moment(at), moment(at.plus(length)))
        ask(getString(R.string.cut), question, getString(R.string.yes_later), R.color.main) {
            keep(whom.plan(PlanKind.ONCE).copy(at = seconds(at), length = length.toMinutes().toInt()), whom.name)
        }
    }

    /** From now on an alarm does the rest. */
    private fun keep(plan: Plan, name: String): Boolean {
        try {
            agendas.edit { it.add(plan) }
        } catch (e: AppError) {
            Work.tell(e.problem, Tone.BAD)
            return false
        }
        askForNotices()
        Work.tell(Message(Text.DONE_PLAN, name), Tone.GOOD)
        return true
    }

    // --- what is planned ---------------------------------------------------------------------

    protected fun openPlans(whom: Whom) {
        val now = System.currentTimeMillis() / 1000
        val there = agendas.load().of(whom.keys)
        val choices = mutableListOf<Choice>()
        for (plan in there) {
            val next = plan.coming(now)?.from?.takeIf { it > now && plan.kind != PlanKind.ONCE }?.let { getString(R.string.plan_next, moment(it)) }
            val both = if (plan.both) getString(R.string.plan_both) else null
            choices += Choice(listOfNotNull(describe(plan), next, both).joinToString(" "), words = true)
            choices += Choice(getString(R.string.stop_plan), R.color.stop) { stop(plan, whom.name) }
        }
        val why = when {
            whom.guest -> getString(R.string.daily_guest, isolated(whom.name)) to R.color.bad
            whom.guarded -> getString(R.string.repeat_guarded) to R.color.dim
            else -> null
        }
        val note = coloured(
            *listOfNotNull(
                getString(R.string.plans_note) to R.color.warn, why, (getString(R.string.plans_none) to R.color.text).takeIf { there.isEmpty() },
            ).toTypedArray(),
        )
        if (!whom.guest) choices += Choice(getString(R.string.periods), R.color.main) { askPeriods(whom) }
        if (!whom.guest && !whom.guarded) choices += Choice(getString(R.string.repeat), R.color.main) { askRepeat(whom) }
        choices += reliable()
        settings.computer?.let { choices += Choice(getString(R.string.plans_send)) { sendPlans(it) } }
        choices += Choice(getString(R.string.close))
        menu(getString(R.string.plans_of, isolated(whom.name)), note, choices)
    }

    @SuppressLint("InlinedApi") // only Android 12 and later say that alarms are not exact
    private fun openExact() = openSystem(ACTION_REQUEST_SCHEDULE_EXACT_ALARM, Uri.fromParts("package", packageName, null))

    /** What Android itself still needs for alarms that ring on time. */
    protected fun reliable() = listOfNotNull(
        if (PlanAlarm.exact(this)) null else Choice(getString(R.string.plans_exact)) { openExact() },
        if (getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(packageName)) null else Choice(getString(R.string.plans_battery)) { openBattery() },
    )

    private fun openBattery() = ask(R.string.plans_battery, R.string.plans_battery_note, R.color.main) {
        openSystem(ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS)
    }

    private fun openSystem(action: String, data: Uri? = null) = try {
        startActivity(Intent(action, data))
    } catch (e: android.content.ActivityNotFoundException) {
        startActivity(Intent(android.provider.Settings.ACTION_SETTINGS))
    }

    /** Nothing of it happens any more, and a cut that it has made is over at once. */
    private fun stop(plan: Plan, name: String) {
        val now = System.currentTimeMillis() / 1000
        val window = plan.running(now) ?: plan.coming(now)?.takeIf { it.from <= now }
        val done = if (plan.both) Text.DONE_PLAN_STOPPED_BOTH else Text.DONE_PLAN_STOPPED
        try {
            agendas.edit { it.stop(listOf(plan.id)) }
        } catch (e: AppError) {
            return Work.tell(e.problem, Tone.BAD)
        }
        if (window == null) return Work.tell(Message(done, name), if (plan.both) Tone.WARN else Tone.GOOD)
        Work.devices(this, done, name) { endPlanned(plan.keys, window.to, plan.person) }
    }

    // --- making a plan -----------------------------------------------------------------------

    /** A menu with lines for the parts of a plan, a sentence that says what will happen or why it
     * cannot be, and the button that starts it. Returns the form, and what to call after a change. */
    private fun editor(whom: Whom, title: Int, make: () -> Plan): Pair<View, () -> Unit> {
        fun wrong(plan: Plan) = try {
            plan.check()
            null
        } catch (e: AppError) {
            e.problem
        }
        val start = Choice(getString(R.string.start_plan), R.color.main, half = true, stays = true) {
            val plan = make()
            if (wrong(plan) == null) { // the button is off otherwise, and the red sentence says why
                dialog?.dismiss()
                agreed(whom) { keep(plan, whom.name) }
            }
        }
        val note = coloured(isolated(whom.name) to R.color.title, getString(R.string.plan_needs_phone) to R.color.warn)
        val column = menu(getString(title), note, listOf(start, Choice(getString(R.string.cancel), half = true))).findViewById<LinearLayout>(R.id.choices)
        val act = column.findViewById<View>(R.id.one) // before the lines are there, which have buttons too
        val form = layoutInflater.inflate(R.layout.plan, column, false)
        column.addView(form, 1) // below the note
        return form to {
            val plan = make()
            val problem = wrong(plan)
            form.findViewById<TextView>(R.id.plan_result).run {
                text = problem?.let { words(it) } ?: describe(plan)
                setTextColor(getColor(if (problem == null) R.color.good else R.color.bad))
            }
            enable(act, problem == null)
        }
    }

    private fun askPeriods(whom: Whom) {
        var periods = listOf(18 * 60 to 19 * 60)
        var days = List(7) { true }
        val (form, follow) = editor(whom, R.string.periods) { whom.plan(PlanKind.HOURS).copy(periods = periods, days = days) }
        val lines = form.findViewById<LinearLayout>(R.id.plan_lines)
        val more = form.findViewById<View>(R.id.plan_more)

        fun draw() {
            lines.removeAllViews()
            for ((index, period) in periods.withIndex()) {
                val line = layoutInflater.inflate(R.layout.period, lines, false)
                fun change(new: Pair<Int, Int>?) {
                    periods = periods.toMutableList().apply { if (new == null) removeAt(index) else set(index, new) }
                    draw()
                }
                fun side(id: Int, words: Int, minute: Int, new: (Int) -> Pair<Int, Int>) = line.findViewById<Button>(id).run {
                    text = getString(words, isolated(clockText(minute)))
                    setOnClickListener { pick(minute) { change(new(it)) } }
                }
                side(R.id.one, R.string.daily_from, period.first) { it to period.second }
                side(R.id.two, R.string.daily_to, period.second) { period.first to it }
                line.findViewById<Button>(R.id.less).run {
                    contentDescription = getString(R.string.remove_period, isolated(clockText(period.first)))
                    setOnClickListener { change(null) }
                    visibility = if (periods.size > 1) View.VISIBLE else View.GONE
                }
                lines.addView(line)
            }
            more.visibility = if (periods.size < MOST_PERIODS) View.VISIBLE else View.GONE
            follow()
        }
        more.setOnClickListener {
            val from = (periods.last().second + 60) % (24 * 60)
            periods = periods + (from to (from + 60) % (24 * 60))
            draw()
        }
        form.findViewById<View>(R.id.plan_days).visibility = View.VISIBLE
        week(form.findViewById(R.id.plan_week), days) {
            days = it
            follow()
        }
        draw()
    }

    private fun askRepeat(whom: Whom) {
        var plan = whom.plan(PlanKind.REPEAT).copy(times = 2, length = 5, gap = 10, random = true)
        val (form, follow) = editor(whom, R.string.repeat) { plan.copy(at = seconds(beginning())) }
        val lines = form.findViewById<LinearLayout>(R.id.plan_lines)
        fun change(new: Plan) {
            plan = new
            follow()
        }
        Lines(lines).run {
            either(R.string.repeat_per, R.string.repeat_per_hour, R.string.repeat_per_day) { change(plan.copy(per = if (it) Round.HOUR else Round.DAY)) }
            number(R.string.repeat_times, plan.times, 1) { change(plan.copy(times = it)) }
            number(R.string.repeat_length, plan.length, 5) { change(plan.copy(length = it)) }
            number(R.string.repeat_gap, plan.gap, 5) { change(plan.copy(gap = it)) }
            either(R.string.repeat_order, R.string.repeat_random, R.string.repeat_regular) { change(plan.copy(random = it)) }
            either(R.string.repeat_until, R.string.repeat_until_stopped, R.string.repeat_until_round) { change(plan.copy(again = it)) }
        }
        follow()
    }

    /** Questions below each other, each with its answer in place. */
    protected inner class Lines(private val lines: LinearLayout) {
        fun heading(words: Int): TextView = heading(getString(words))

        fun heading(words: String) = (layoutInflater.inflate(R.layout.words, lines, false) as TextView).also {
            it.text = words
            lines.addView(it)
        }

        fun either(words: Int, one: Int, two: Int, now: Boolean = true, first: (Boolean) -> Unit) {
            heading(words)
            val pair = layoutInflater.inflate(R.layout.pair, lines, false)
            val buttons = listOf(R.id.one, R.id.two).map { pair.findViewById<Button>(it) }
            for ((button, label) in buttons.zip(listOf(one, two))) button.run {
                setText(label)
                backgroundTintList = getColorStateList(chosen((this === buttons[0]) == now))
                setOnClickListener {
                    for (each in buttons) each.backgroundTintList = getColorStateList(chosen(each === this))
                    first(this === buttons[0])
                }
            }
            lines.addView(pair)
        }

        /** What is no number counts as 0. */
        fun number(words: Int, now: Int, step: Int, least: Int = 1, set: (Int) -> Unit) = number(getString(words), now, step, least, set)

        fun number(words: String, now: Int, step: Int, least: Int = 1, set: (Int) -> Unit): TextView {
            val label = heading(words)
            val line = layoutInflater.inflate(R.layout.number, lines, false)
            val field = line.findViewById<EditText>(R.id.number)
            field.id = View.generateViewId() // the same form is there several times
            label.labelFor = field.id
            if (least < 0) field.inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_SIGNED
            field.setText("$now")
            fun value() = field.text.toString().toIntOrNull() ?: 0
            for ((id, name) in listOf(R.id.less to R.string.less_of, R.id.more to R.string.more_of)) line.findViewById<Button>(id).run {
                contentDescription = getString(name, words)
                setOnClickListener {
                    val old = value()
                    field.setText("${if (id == R.id.more) (old.floorDiv(step) + 1) * step else maxOf((old - 1).floorDiv(step) * step, least)}")
                }
            }
            field.addTextChangedListener(object : TextWatcher {
                override fun beforeTextChanged(text: CharSequence?, start: Int, count: Int, after: Int) {}
                override fun onTextChanged(text: CharSequence?, start: Int, before: Int, count: Int) {}
                override fun afterTextChanged(text: Editable?) = set(value())
            })
            lines.addView(line)
            return label
        }
    }

    // --- hours that come back every week, which the router keeps -----------------------------------

    /** Gives null when there should be none any more. `now` is what there is already. Hours that the
     * router cannot keep alone become a period that this phone begins. */
    protected fun askHours(whom: Whom, now: Daily?, madeUp: Boolean, go: (Daily?) -> Unit) {
        var wanted = now ?: Daily(22 * 60, 6 * 60)
        val save = Choice(getString(R.string.save), R.color.main, half = true, stays = true) {
            if (wanted.possible || wanted.daytime) { // the button is off otherwise, and the red sentence says why
                dialog?.dismiss()
                if (wanted.possible) go(wanted) else agreed(whom) { keepPeriod(whom, wanted, now != null, go) }
            }
        }
        val remove = Choice(getString(R.string.daily_off), R.color.stop) { go(null) }
        val choices = listOf(save, Choice(getString(R.string.cancel), half = true)) + if (now == null) emptyList() else listOf(remove)
        val column = menu(isolated(whom.name), getString(R.string.daily_note), choices).findViewById<LinearLayout>(R.id.choices)
        val form = layoutInflater.inflate(R.layout.daily, column, false)
        column.addView(form, 1) // below the note
        val (start, end) = listOf(R.id.daily_start, R.id.daily_end).map { form.findViewById<Button>(it) }

        fun show() {
            val (from, to) = listOf(wanted.start, wanted.end).map { isolated(clockText(it)) }
            start.text = getString(R.string.daily_from, from)
            end.text = getString(R.string.daily_to, to)
            val (said, colour) = when {
                wanted.possible -> hours(wanted) to R.color.good
                wanted.daytime -> getString(R.string.daily_daytime, from, to) to R.color.warn
                wanted.days.none { it } -> getString(R.string.daily_no_day) to R.color.bad
                else -> getString(R.string.daily_midnight) to R.color.bad
            }
            form.findViewById<TextView>(R.id.daily_result).run {
                text = said
                setTextColor(getColor(colour))
            }
            column.findViewById<Button>(R.id.one).run { // the button that saves
                setText(if (wanted.daytime) R.string.save_period else R.string.save)
                enable(this, wanted.possible || wanted.daytime)
            }
        }

        fun change(new: Daily) {
            wanted = new
            show()
        }
        start.setOnClickListener { pick(wanted.start) { change(wanted.copy(start = it)) } }
        end.setOnClickListener { pick(wanted.end) { change(wanted.copy(end = it)) } }
        for ((id, hours) in USUAL) form.findViewById<Button>(id).run {
            val (from, to) = hours
            text = getString(R.string.daily_times, isolated(clockText(from * 60)), isolated(clockText(to * 60)))
            setOnClickListener { change(wanted.copy(start = from * 60, end = to * 60)) }
        }
        week(form.findViewById(R.id.daily_week), wanted.days) { change(wanted.copy(days = it)) }
        form.findViewById<View>(R.id.daily_random).visibility = if (madeUp) View.VISIBLE else View.GONE
        show()
    }

    /** It takes the place of the hours from before. */
    private fun keepPeriod(whom: Whom, daily: Daily, replaces: Boolean, go: (Daily?) -> Unit) {
        val kept = keep(whom.plan(PlanKind.HOURS).copy(periods = listOf(daily.start to daily.end), days = daily.days), whom.name)
        if (kept && replaces) go(null)
    }

    /** A box for each day, as a calendar has them. */
    protected fun week(week: LinearLayout, now: List<Boolean>, changed: (List<Boolean>) -> Unit) {
        var days = now
        val names = resources.getStringArray(R.array.days)
        for (some in weekOrder().chunked(if (settings.textSize > 100) 2 else 3)) {
            val line = LinearLayout(this)
            for (day in some) line.addView((layoutInflater.inflate(R.layout.day, line, false) as CheckBox).apply {
                text = names[day]
                isChecked = days[day]
                setOnCheckedChangeListener { _, on ->
                    days = days.mapIndexed { index, old -> if (index == day) on else old }
                    changed(days)
                }
            })
            week.addView(line)
        }
    }

    private companion object {
        /** Hours that one button fills in. */
        val USUAL = listOf(R.id.usual_1 to (22 to 6), R.id.usual_2 to (23 to 7), R.id.usual_3 to (0 to 6))
        val STARTS = listOf(
            R.string.later_0 to Duration.ZERO, R.string.later_5 to Duration.ofMinutes(5),
            R.string.later_15 to Duration.ofMinutes(15), R.string.later_60 to Duration.ofHours(1),
        )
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
