package weip.app

import android.content.Context
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.util.AttributeSet
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.TextView

/** The colours of a state. Every pair is easy to read (WCAG AA), and the words in a pill always say
 * what its colour means. A full colour is for what matters. What is usual, or only worth knowing,
 * is `quiet`: a frame around words. What is `bare` has no frame, so nobody takes a time for a state. */
enum class Look(val text: Int, val back: Int, val quiet: Boolean = false, val bare: Boolean = false) {
    CUT(R.color.cut_text, R.color.cut_back),
    REST(R.color.rest_text, R.color.rest_back), // offline now because of its daily hours
    HOURS(R.color.hours_text, R.color.card, quiet = true), // the hours, while it is online
    OWN(R.color.own_text, R.color.own_back),
    SAFE(R.color.safe_text, R.color.safe_back),
    NOTICE(R.color.notice_text, R.color.notice_back), // a guest, or a new one
    HINT(R.color.hint_text, R.color.card, quiet = true), // an address that may change
    BUSY(R.color.busy_text, R.color.busy_back), // uses the network now
    SHARED(R.color.busy_back, R.color.card, quiet = true), // somebody on its way does, and nobody knows who
    ON(R.color.on_text, R.color.on_back),
    AWAY(R.color.dim, R.color.card, quiet = true),
    WIFI(R.color.wifi_text, R.color.wifi_back, quiet = true),
    CABLE(R.color.cable_text, R.color.cable_back, quiet = true),

    // How long ago something was. Each unit has its colour and its picture.
    SECONDS(R.color.age_seconds, R.color.card, quiet = true, bare = true),
    MINUTES(R.color.age_minutes, R.color.card, quiet = true, bare = true),
    HOURS_AGO(R.color.age_hours, R.color.card, quiet = true, bare = true),
    DAYS(R.color.age_days, R.color.card, quiet = true, bare = true),
    MONTHS(R.color.age_months, R.color.card, quiet = true, bare = true),
}

/** `sign` is a small picture in front of the words. */
class Pill(val words: String, val look: Look, val sign: Int? = null)

/** Puts a picture where the words begin, as high as they are. */
fun TextView.sign(picture: Int, colour: Int) {
    val size = (textSize * 1.15f).toInt()
    val image = context.getDrawable(picture)!!.mutate()
    image.setTint(colour)
    image.setBounds(0, 0, size, size)
    setCompoundDrawablesRelative(image, null, null, null)
    compoundDrawablePadding = size / 3
}

/** Short words in coloured frames, as many in a line as fit. */
class Pills(context: Context, attributes: AttributeSet?) : ViewGroup(context, attributes) {
    private val gap = (6 * resources.displayMetrics.density).toInt()

    /** What they say, for the tests. */
    val words get() = (0 until childCount).map { (getChildAt(it) as TextView).text.toString() }

    fun show(pills: List<Pill>) {
        removeAllViews()
        for (pill in pills) {
            val view = LayoutInflater.from(context).inflate(R.layout.pill, this, false) as TextView
            view.text = pill.words
            val colour = context.getColor(pill.look.text)
            view.setTextColor(colour)
            view.background = GradientDrawable().apply {
                // Without a colour of its own it shows the card, which is blue for a person.
                setColor(if (pill.look.back == R.color.card) Color.TRANSPARENT else context.getColor(pill.look.back))
                if (pill.look.quiet && !pill.look.bare) setStroke(resources.displayMetrics.density.toInt().coerceAtLeast(1), colour and 0xFFFFFF or EDGE)
                cornerRadius = 14 * resources.displayMetrics.density
            }
            if (pill.look.bare) view.setPaddingRelative(0, view.paddingTop, gap, view.paddingBottom)
            pill.sign?.let { view.sign(it, colour) }
            addView(view)
        }
        visibility = if (pills.isEmpty()) View.GONE else View.VISIBLE
    }

    /** Calls `place` with each view and where it goes, counted from the side where reading begins.
     * Returns the height. */
    private fun arrange(width: Int, place: (View, Int, Int) -> Unit): Int {
        var across = 0
        var down = 0
        var tallest = 0
        for (view in (0 until childCount).map(::getChildAt)) {
            if (across > 0 && across + view.measuredWidth > width) {
                down += tallest + gap
                across = 0
                tallest = 0
            }
            place(view, across, down)
            across += view.measuredWidth + gap
            tallest = maxOf(tallest, view.measuredHeight)
        }
        return down + tallest
    }

    override fun onMeasure(widthSpec: Int, heightSpec: Int) {
        val width = MeasureSpec.getSize(widthSpec)
        val most = MeasureSpec.makeMeasureSpec(width, MeasureSpec.AT_MOST) // a longer one gets a second line
        measureChildren(most, MeasureSpec.makeMeasureSpec(0, MeasureSpec.UNSPECIFIED))
        setMeasuredDimension(width, arrange(width) { _, _, _ -> })
    }

    override fun onLayout(changed: Boolean, left: Int, top: Int, right: Int, bottom: Int) {
        arrange(width) { view, across, down ->
            val x = if (layoutDirection == LAYOUT_DIRECTION_RTL) width - across - view.measuredWidth else across
            view.layout(x, down, x + view.measuredWidth, down + view.measuredHeight)
        }
    }

    private companion object {
        const val EDGE = 0x73000000 // see-through, so that the words stay the strongest part
    }
}
