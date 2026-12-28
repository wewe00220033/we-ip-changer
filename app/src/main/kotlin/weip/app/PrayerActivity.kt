package weip.app

import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.text.InputType
import android.view.View
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import java.time.LocalDateTime
import org.json.JSONException
import org.json.JSONObject
import weip.AppError
import weip.City
import weip.MOST_ADJUST
import weip.Method
import weip.NOTICES
import weip.PRAYERS
import weip.Place
import weip.PrayerBook
import weip.PrayerPlan
import weip.Sky
import weip.Summer
import weip.Text
import weip.WHOLE_DAY
import weip.clockText
import weip.toJson

/** Cuts around the prayers: the times of today, every plan, and what is to happen with it. */
class PrayerActivity : PlanScreen() {
    private val shelf by lazy { PrayerShelf(this) }
    private val later = Runnable { onTime() }
    private val now get() = System.currentTimeMillis() / 1000

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        setTitle(R.string.ui_prayer)
        setContentView(R.layout.prayer)
        onClick(R.id.back) { finish() }
        onClick(R.id.new_cut) { edit(null) }
        onClick(R.id.place) { openPlace() }
        onClick(R.id.pause) { pause() }
    }

    override fun onStart() {
        super.onStart()
        if (shelf.load().plans.isNotEmpty()) askForNotices()
        // The computer may have something new, or nothing of what was changed here.
        if (settings.prayerComputer != null && now - settings.prayerMet > 60) Work.plans(this, hand = true, say = false)
        window.decorView.postDelayed(later, EVERY)
    }

    override fun onStop() {
        window.decorView.removeCallbacks(later)
        super.onStop()
    }

    /** Something begins or ends. */
    private fun onTime() {
        if (dialog?.isShowing != true) draw()
        window.decorView.postDelayed(later, EVERY)
    }

    // --- what it shows ---------------------------------------------------------------------------

    override fun draw() {
        val book = shelf.load()
        val now = now
        label(R.id.headline).run {
            text = if (Work.busy) getString(R.string.working) else Work.homeResult?.takeIf { it.message.text in ABOUT }?.let { words(it.message) }.orEmpty()
            setTextColor(getColor(colour(if (Work.busy) null else Work.homeResult?.tone)))
            visibility = if (text.isEmpty()) View.GONE else View.VISIBLE
        }
        findViewById<View>(R.id.progress).visibility = if (Work.busy) View.VISIBLE else View.INVISIBLE
        showTimes(book, now)
        // What to know at once is above the plans, and what is always the same below them.
        val (dim, urgent) = notes(book, now).partition { it.second == R.color.dim || it.second == R.color.good }
        for ((id, some) in listOf(R.id.warnings to urgent, R.id.notes to dim)) {
            label(id).text = coloured(*some.toTypedArray())
            label(id).visibility = if (some.isEmpty()) View.GONE else View.VISIBLE
        }
        findViewById<LinearLayout>(R.id.reliable).run {
            removeAllViews()
            if (book.plans.isNotEmpty()) addTo(this, reliable())
        }
        val names = Notices.names(this)
        findViewById<LinearLayout>(R.id.list).run {
            removeAllViews()
            for (plan in book.plans) addView(card(book, plan, names, now))
        }
        findViewById<View>(R.id.empty).visibility = if (book.plans.isEmpty()) View.VISIBLE else View.GONE
        label(R.id.pause).setText(if (book.paused > now) R.string.ui_prayer_resume else R.string.ui_prayer_pause)
        enable(R.id.pause, book.plans.isNotEmpty() || book.paused > now)
        keepScreenOn()
    }

    private fun showTimes(book: PrayerBook, now: Long) {
        val place = book.place
        label(R.id.city).text = getString(R.string.prayer_times_of, nameOf(place.city))
        val at = place.times(book.today(now)).at
        val next = at.filterValues { it > now }.minByOrNull { it.value }?.key
        findViewById<LinearLayout>(R.id.times).run {
            removeAllViews()
            for (some in at.keys.chunked(if (settings.textSize > 115) 2 else 3)) {
                val line = LinearLayout(context)
                for (sky in some) {
                    line.addView(layoutInflater.inflate(R.layout.prayer_time, line, false).apply {
                        findViewById<TextView>(R.id.name).text = nameOf(sky)
                        findViewById<TextView>(R.id.time).text = timeText(place, at.getValue(sky))
                        if (sky == next) setBackgroundColor(getColor(R.color.main))
                    })
                }
                addView(line)
            }
        }
    }

    private fun notes(book: PrayerBook, now: Long): List<Pair<String, Int>> {
        val times = book.place.times(book.today(now))
        fun about(words: Int, some: List<Sky>) = if (some.isEmpty()) null else getString(words, listed(some.map { nameOf(it) })) to R.color.warn
        val (here, there) = listOf(LocalDateTime.now(), book.place.wall(now)).map { clockText(it.hour * 60 + it.minute) }
        val problem = settings.prayerProblem
        val met = settings.prayerMet
        val computer = when {
            book.plans.isEmpty() -> null
            settings.prayerComputer == null -> getString(R.string.prayer_alone) to R.color.dim
            problem != null -> words(weip.Message(problem)) to R.color.warn
            met == 0L -> null
            settings.prayerReady -> getString(R.string.prayer_computer_same, moment(met)) to R.color.good
            else -> getString(R.string.prayer_computer_unlinked, moment(met)) to R.color.warn
        }
        return listOfNotNull(
            if (book.paused > now) getString(R.string.prayer_holiday, moment(book.place, book.paused, now)) to R.color.bad else null,
            getString(R.string.prayer_no_adhan) to R.color.dim,
            about(R.string.prayer_guessed, Sky.entries.filter { it in times.guessed }), about(R.string.prayer_missing, Sky.entries.filter { it !in times.at }),
            if (here == there) null else getString(R.string.prayer_clock, nameOf(book.place.city), isolated(here), isolated(there)) to R.color.warn,
            if (book.plans.isEmpty()) null else getString(R.string.prayer_needs_phone) to R.color.dim,
            computer,
        )
    }

    private fun card(book: PrayerBook, plan: PrayerPlan, names: Map<String, String>, now: Long): View {
        val card = layoutInflater.inflate(R.layout.prayer_plan, findViewById(R.id.list), false) as LinearLayout
        card.findViewById<TextView>(R.id.name).text = whom(plan, names)
        card.findViewById<TextView>(R.id.details).text = rules(plan)
        card.findViewById<TextView>(R.id.state).text = coloured(*states(book, plan, now).toTypedArray(), between = "\n")
        val choices = mutableListOf<Choice>()
        val running = book.running(plan, now) != null
        if (running) {
            choices += Choice(getString(R.string.ui_prayer_release), R.color.main) { act { it.release(plan.id, this.now, ms) } }
            choices += Choice(getString(R.string.ui_prayer_more), half = true) { act { it.more(plan.id, MORE, this.now, ms) } }
        }
        choices += if (!plan.enabled || plan.paused > now) {
            Choice(getString(R.string.ui_prayer_on), R.color.main, half = true) { act { book -> book.plan(plan.id)?.let { book.keep(it.copy(enabled = true, paused = 0), ms) } ?: book } }
        } else {
            Choice(getString(R.string.ui_prayer_stop), R.color.stop, half = true) { stop(plan.id) }
        }
        choices += Choice(getString(R.string.ui_prayer_edit), half = true) { edit(plan.id) }
        if (!running) choices += Choice(getString(R.string.ui_prayer_cut_now), half = true) { cutNow(plan.id, whom(plan, names)) }
        addTo(card, choices)
        return card
    }

    // --- what it does ----------------------------------------------------------------------------

    private val ms get() = System.currentTimeMillis()

    /** Changes what is planned. If that begins or ends a cut now, it is done at once. */
    private fun act(change: (PrayerBook) -> PrayerBook) {
        try {
            shelf.change(change)
        } catch (e: AppError) {
            Work.tell(e.problem, Tone.BAD)
            return
        }
        Work.plans(this, hand = true)
        draw()
    }

    private fun edit(id: String?) = startActivity(Intent(this, PrayerEditActivity::class.java).putExtra(PrayerEditActivity.ID, id))

    private fun cutNow(id: String, whom: String) {
        val lengths = BY_HAND.map { minutes -> Choice(spanText(minutes * 60L), half = true) { act { it.begin(id, minutes, now, ms) } } }
        menu(getString(R.string.ui_prayer_cut_now), "$whom\n\n${getString(R.string.prayer_now_title)}", lengths + Choice(getString(R.string.cancel)))
    }

    /** Like an alarm: only the next one, only today, for some days, or for good. */
    private fun stop(id: String) {
        val book = shelf.load()
        val plan = book.plan(id) ?: return
        val now = now
        val today = "${book.today(now)}"
        val parts = book.parts(plan, now)
        val back = parts.filter { it.skipped && it.start > now }
        val choices = mutableListOf<Choice>()
        fun called(words: Int, part: weip.Part) = getString(words, nameOf(part.slot), moment(book.place, part.start, now))
        book.comingPart(plan, now)?.let { part ->
            choices += Choice(called(R.string.prayer_stop_next, part), R.color.main) { act { it.skip(id, part.key, true, ms) } }
        }
        if (parts.any { it.key.startsWith(today) && it.end > now && !it.skipped }) {
            choices += Choice(getString(R.string.prayer_stop_today)) { act { it.skip(id, "$today/$WHOLE_DAY", true, ms) } }
        }
        if (back.count { it.key.startsWith(today) } > 1) {
            choices += Choice(getString(R.string.prayer_back_today)) { act { it.skip(id, "$today/$WHOLE_DAY", false, ms) } }
        }
        for (part in back) choices += Choice(called(R.string.prayer_back, part)) { act { it.skip(id, part.key, false, ms) } }
        fun changed(change: (PrayerPlan) -> PrayerPlan) = act { all -> all.plan(id)?.let { all.keep(change(it), ms) } ?: all }
        choices += Choice(getString(R.string.prayer_stop_days)) { days { until -> changed { it.copy(paused = until) } } }
        choices += Choice(getString(R.string.prayer_stop_always), R.color.stop) { changed { it.copy(enabled = false) } }
        choices += Choice(getString(R.string.prayer_stop_delete), R.color.stop) {
            val delete = getString(R.string.prayer_stop_delete)
            ask(delete, getString(R.string.prayer_delete_ask, whom(plan, Notices.names(this))), delete, R.color.stop) { act { it.remove(id, ms) } }
        }
        menu(getString(R.string.prayer_stop_title), getString(R.string.prayer_stop_note), choices + Choice(getString(R.string.cancel)))
    }

    /** Until the beginning of a day, in seconds since 1970. */
    private fun days(go: (Long) -> Unit) {
        val choices = HOLIDAYS.map { (days, label) ->
            Choice(getString(label), half = true) { shelf.load().run { go(place.at(today(now).plusDays(days), 0)) } }
        }
        menu(getString(R.string.prayer_days_title), getString(R.string.prayer_days_note), choices + Choice(getString(R.string.cancel)))
    }

    private fun pause() = if (shelf.load().paused > now) act { it.pause(0, ms) } else days { until -> act { it.pause(until, ms) } }

    // --- where, how, and how the user's mosque differs -------------------------------------------------

    private fun openPlace() {
        val book = shelf.load()
        val place = book.place
        fun keep(new: Place, notice: Int = book.notice) {
            act { it.set(new, notice, ms) }
            openPlace()
        }
        fun setting(name: Int, value: String, half: Boolean = false, open: () -> Unit) =
            Choice(getString(R.string.prayer_setting, getString(name), value), half = half, action = open)
        fun <T> choose(name: Int, all: List<T>, now: T, half: Boolean, words: (T) -> String, chosen: (T) -> Unit) = menu(
            getString(name), "", all.map { Choice(words(it), chosen(it == now), half = half) { chosen(it) } } + Choice(getString(R.string.cancel)) { openPlace() },
        )
        fun school(asr: Int) = getString(if (asr == 1) R.string.prayer_school_1 else R.string.prayer_school_2)
        val choices = listOfNotNull(
            setting(R.string.prayer_city, nameOf(place.city)) {
                choose(R.string.prayer_city, City.entries + null, place.city, true, { nameOf(it) }) { if (it == null) openPoint(place, ::keep) else keep(place.copy(city = it)) }
            },
            setting(R.string.prayer_setting_adjust, place.adjust.joinToString(" ") { isolated("$it") }) { openAdjust(place, ::keep) },
            setting(R.string.prayer_notice, noticeText(book.notice)) {
                choose(R.string.prayer_notice, NOTICES, book.notice, false, { noticeText(it) }) { keep(place, it) }
            },
            setting(R.string.prayer_method, nameOf(place.method)) {
                choose(R.string.prayer_method, Method.entries, place.method, false, { nameOf(it) }) { keep(place.copy(method = it)) }
            },
            if (place.method != Method.MAKKAH) null else setting(R.string.prayer_ramadan, getString(if (place.ramadan) R.string.prayer_yes else R.string.prayer_no)) {
                keep(place.copy(ramadan = !place.ramadan))
            },
            setting(R.string.prayer_school, school(place.asr)) { choose(R.string.prayer_school, listOf(1, 2), place.asr, false, ::school) { keep(place.copy(asr = it)) } },
            setting(R.string.prayer_summer, nameOf(place.summer)) {
                choose(R.string.prayer_summer, Summer.entries, place.summer, false, { nameOf(it) }) { keep(place.copy(summer = it)) }
            },
            Choice(getString(R.string.ui_prayer_export), half = true) { file(Intent.ACTION_CREATE_DOCUMENT, EXPORT) },
            Choice(getString(R.string.ui_prayer_import), half = true) { file(Intent.ACTION_OPEN_DOCUMENT, IMPORT) },
            Choice(getString(R.string.close)),
        )
        menu(getString(R.string.ui_prayer_place), getString(R.string.prayer_no_adhan), choices)
    }

    private fun openPoint(place: Place, keep: (Place) -> Unit) {
        lateinit var form: View
        val save = Choice(getString(R.string.save), R.color.main, half = true, stays = true) {
            fun read(id: Int, most: Double): Double? = form.findViewById<EditText>(id).run {
                text.toString().trim().toDoubleOrNull()?.takeIf { it in -most..most }.also { if (it == null) error = getString(R.string.prayer_place_wrong) }
            }
            val lat = read(R.id.first, 90.0)
            val lon = read(R.id.second, 180.0)
            if (lat != null && lon != null) keep(place.copy(city = null, lat = lat, lon = lon))
        }
        form = menu(getString(R.string.city_own), "", listOf(save, Choice(getString(R.string.cancel), half = true) { openPlace() }))
        val here = place.point
        for ((label, field, value) in listOf(Triple(R.id.first_label, R.id.first, here.first), Triple(R.id.second_label, R.id.second, here.second))) {
            form.field(label, field, if (field == R.id.first) R.string.prayer_lat else R.string.prayer_lon).run {
                inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_SIGNED or InputType.TYPE_NUMBER_FLAG_DECIMAL
                setText("$value")
            }
        }
    }

    private fun openAdjust(place: Place, keep: (Place) -> Unit) {
        var adjust = place.adjust
        val good = { adjust.all { it in -MOST_ADJUST..MOST_ADJUST } }
        val save = Choice(getString(R.string.save), R.color.main, half = true, stays = true) { if (good()) keep(place.copy(adjust = adjust)) }
        val column: LinearLayout = menu(getString(R.string.prayer_setting_adjust), getString(R.string.prayer_adjust), listOf(save, Choice(getString(R.string.cancel), half = true) { openPlace() }))
            .findViewById(R.id.choices)
        val act = column.findViewById<View>(R.id.one)
        val form = layoutInflater.inflate(R.layout.plan, column, false)
        column.addView(form, column.indexOfChild(act.parent as View))
        val labels = mutableListOf<TextView>()
        fun follow() {
            val at = place.copy(adjust = if (good()) adjust else place.adjust).run { times(wall(now).toLocalDate()).at }
            for ((sky, label) in PRAYERS.zip(labels)) label.text = getString(R.string.prayer_setting, nameOf(sky), at[sky]?.let { timeText(place, it) } ?: "–")
            form.findViewById<TextView>(R.id.plan_result).run {
                text = if (good()) "" else getString(R.string.prayer_place_wrong)
                setTextColor(getColor(R.color.bad))
            }
            enable(act, good())
        }
        Lines(form.findViewById(R.id.plan_lines)).run {
            for ((index, sky) in PRAYERS.withIndex()) labels += number(nameOf(sky), adjust[index], 1, -MOST_ADJUST) { new ->
                adjust = adjust.toMutableList().also { it[index] = new }
                follow()
            }
        }
        follow()
    }

    // --- a file --------------------------------------------------------------------------------------

    /** Android's own window asks where it is, so the app needs no permission. */
    private fun file(action: String, request: Int) {
        val ask = Intent(action).addCategory(Intent.CATEGORY_OPENABLE).setType(if (request == EXPORT) "application/json" else "*/*")
        if (request == EXPORT) ask.putExtra(Intent.EXTRA_TITLE, "prayer-plans.json")
        try {
            @Suppress("DEPRECATION")
            startActivityForResult(ask, request)
        } catch (e: ActivityNotFoundException) {
            said(R.string.prayer_file_failed)
        }
    }

    private fun said(words: Int) = menu(getString(R.string.ui_prayer), getString(words), listOf(Choice(getString(R.string.close))))

    @Deprecated("The plain way of Android, without another library")
    override fun onActivityResult(request: Int, answer: Int, data: Intent?) {
        super.onActivityResult(request, answer, data)
        val file = data?.data?.takeIf { answer == RESULT_OK } ?: return
        if (request == EXPORT) export(file) else if (request == IMPORT) take(file)
    }

    fun export(target: Uri) = said(
        try {
            contentResolver.openOutputStream(target, "wt")!!.use { it.write(toJson(shelf.load().toMap()).toByteArray()) }
            R.string.prayer_exported
        } catch (e: Exception) { // each app that offers files fails in its own way
            R.string.prayer_file_failed
        },
    )

    fun take(source: Uri) {
        val text = try {
            contentResolver.openInputStream(source)!!.use { it.bufferedReader().readText() }
        } catch (e: Exception) {
            return Unit.also { said(R.string.prayer_file_failed) }
        }
        try {
            val given = PrayerBook.read(JSONObject(text))
            act { it.merge(given) }
            said(R.string.prayer_imported)
        } catch (e: JSONException) {
            said(R.string.prayer_file_damaged)
        } catch (e: AppError) {
            said(R.string.prayer_file_damaged)
        }
    }

    companion object {
        const val EXPORT = 1
        const val IMPORT = 2
        private const val EVERY = 20_000L
        private const val MORE = 10 // minutes
        private val BY_HAND = listOf(15, 30, 45, 60)
        private val HOLIDAYS = listOf(1L to R.string.prayer_days_1, 3L to R.string.prayer_days_3, 7L to R.string.prayer_days_7, 30L to R.string.prayer_days_30)

        /** What this screen says of the last job. The rest belongs to the list of devices. */
        private val ABOUT = setOf(
            Text.PRAYER_CUT, Text.PRAYER_ASLEEP, Text.PRAYER_GUARDED, Text.PRAYER_FREED, Text.PRAYER_PROBLEM, Text.PRAYER_SAVED, Text.PRAYER_STILL_HOURS,
        )
    }
}
