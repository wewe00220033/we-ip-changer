package weip

import java.time.DayOfWeek
import java.time.Instant
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.temporal.TemporalAdjusters
import kotlin.math.abs
import kotlin.math.acos
import kotlin.math.asin
import kotlin.math.atan
import kotlin.math.cos
import kotlin.math.floor
import kotlin.math.sin
import kotlin.math.tan

/** When the prayers are, worked out here: no internet, no location and no other library.
 *
 * The place of the sun follows Jean Meeus, "Astronomical Algorithms", as the MIT licensed library
 * Adhan does. Every result is a whole minute in seconds since 1970, so no clock change can move it;
 * summer time only decides how it is shown. The Windows program has the same sums in prayers.py,
 * and both are checked against prayer_vectors.json. */

/** What a cut can be tied to, in the order of the day. */
enum class Sky { FAJR, SUNRISE, DHUHR, ASR, MAGHRIB, ISHA }

val PRAYERS = Sky.entries - Sky.SUNRISE

/** How far below the horizon the sun is for fajr and for isha. For Makkah isha is a time after maghrib. */
enum class Method(internal val dawn: Double, internal val dusk: Double?) {
    EGYPT(19.5, 17.5), MWL(18.0, 17.0), MAKKAH(18.5, null), KARACHI(18.0, 18.0), ISNA(15.0, 15.0)
}

enum class Summer { AUTO, ON, OFF }

enum class City(internal val lat: Double, internal val lon: Double) {
    CAIRO(30.0444, 31.2357), GIZA(30.0131, 31.2089), ALEXANDRIA(31.2001, 29.9187),
    QALYUBIA(30.466, 31.1848), DAKAHLIA(31.0409, 31.3785), SHARQIA(30.5877, 31.502),
    GHARBIA(30.7865, 31.0004), MONUFIA(30.5526, 31.009), BEHEIRA(31.0341, 30.4682),
    KAFR_EL_SHEIKH(31.1107, 30.9388), DAMIETTA(31.4165, 31.8133), PORT_SAID(31.2653, 32.3019),
    ISMAILIA(30.5965, 32.2715), SUEZ(29.9668, 32.5498), NORTH_SINAI(31.1316, 33.7984),
    SOUTH_SINAI(28.2364, 33.6254), RED_SEA(27.2579, 33.8116), MATRUH(31.3543, 27.2373),
    FAIYUM(29.3084, 30.8428), BENI_SUEF(29.0661, 31.0994), MINYA(28.0871, 30.7618),
    ASYUT(27.181, 31.1837), NEW_VALLEY(25.439, 30.5586), SOHAG(26.5591, 31.6957),
    QENA(26.1551, 32.716), LUXOR(25.6872, 32.6396), ASWAN(24.0889, 32.8998),
}

const val MOST_ADJUST = 30 // minutes
private const val HORIZON = 0.833 // degrees: the size of the sun, and what the air bends
private const val EGYPT = 120 // minutes ahead of UTC, without summer time
private const val DAY = 24 * 60

data class Place(
    val city: City? = City.CAIRO, // or null for `lat` and `lon`
    val lat: Double = 0.0,
    val lon: Double = 0.0,
    val method: Method = Method.EGYPT,
    val asr: Int = 1, // the length of the shadow: 1 for most schools, 2 for the Hanafi one
    val ramadan: Boolean = false, // for Makkah, where isha is later then
    val summer: Summer = Summer.AUTO,
    val adjust: List<Int> = List(5) { 0 }, // minutes for each of PRAYERS, to follow the mosque nearby
) {
    /** Latitude and longitude. */
    val point get() = (city?.lat ?: lat) to (city?.lon ?: lon)

    /** The moments of a day in seconds since 1970, and those that are only estimated. */
    class Times(val at: Map<Sky, Long>, val guessed: Set<Sky>)

    /** Each prayer and sunrise on this day of the place's calendar. Far in the north or south the
     * night has no end or no beginning for some weeks, and it is estimated. A day without sunrise
     * or sunset has only what there is. */
    fun times(date: LocalDate): Times {
        val (lat, lon) = point
        // On the other side of the date line the same day is another one.
        val day = date.minusDays(whole((offset(midnight(date)) / 60.0 - lon / 15) / 24))
        fun moment(side: Int, height: (Double) -> Double = { 0.0 }) = sunAt(day, lat, lon, side, height)
        val rise = moment(-1) { -HORIZON }
        val down = moment(1) { -HORIZON }
        val found = mutableMapOf(
            Sky.SUNRISE to rise, Sky.DHUHR to moment(0), Sky.MAGHRIB to down, Sky.FAJR to moment(-1) { -method.dawn },
            Sky.ASR to moment(1) { tilt -> degrees(atan(1 / (asr + tan(radians(abs(lat - tilt)))))) },
            Sky.ISHA to if (method.dusk != null) moment(1) { -method.dusk } else down?.plus(if (ramadan) 120 else 90),
        )
        val guessed = mutableSetOf<Sky>()
        if (rise != null && down != null) {
            val seventh = (rise + DAY - down) / 7 // a usual rule where the sky stays too bright
            for ((name, instead) in listOf(Sky.FAJR to rise - seventh, Sky.ISHA to down + seventh)) {
                if (found[name] == null) {
                    found[name] = instead
                    guessed += name
                }
            }
        }
        val at = Sky.entries.mapNotNull { name ->
            val exact = found[name] ?: return@mapNotNull null
            name to midnight(day) + whole(exact + (adjust.getOrNull(PRAYERS.indexOf(name)) ?: 0)) * 60
        }
        return Times(at.toMap(), guessed)
    }

    /** Minutes that the clocks there are ahead of UTC. For own coordinates that is the time zone of
     * this device. */
    fun offset(moment: Long, zone: ZoneId = ZoneId.systemDefault()): Int {
        val instant = Instant.ofEpochSecond(moment)
        if (summer != Summer.AUTO) {
            return (if (city != null) EGYPT else zone.rules.getStandardOffset(instant).totalSeconds / 60) + if (summer == Summer.ON) 60 else 0
        }
        if (city != null) return EGYPT + if (egyptSummer(moment)) 60 else 0
        return zone.rules.getOffset(instant).totalSeconds / 60
    }

    /** When the clock on the wall shows this minute, in seconds since 1970. */
    fun at(date: LocalDate, minute: Int): Long {
        val wall = midnight(date) + minute * 60L
        val first = wall - offset(wall) * 60L
        return wall - offset(first) * 60L
    }

    /** What the clocks there show. */
    fun wall(moment: Long): LocalDateTime = LocalDateTime.ofEpochSecond(moment + offset(moment) * 60L, 0, ZoneOffset.UTC)
}

private fun radians(degrees: Double) = degrees / 180 * Math.PI

private fun degrees(radians: Double) = radians / Math.PI * 180

/** Python and Kotlin round halves differently, so both do it this way. */
private fun whole(number: Double) = floor(number + 0.5).toLong()

/** Of UTC, in seconds since 1970. */
private fun midnight(date: LocalDate) = date.toEpochDay() * 86400

/** The declination in degrees, and how many minutes the sun is ahead of the clock. */
private fun sun(day: LocalDate, minute: Double): Pair<Double, Double> {
    val t = (day.toEpochDay() + 2440587.5 + minute / DAY - 2451545) / 36525
    val mean = radians((280.46646 + t * (36000.76983 + t * 0.0003032)).mod(360.0))
    val way = radians((357.52911 + t * (35999.05029 - t * 0.0001537)).mod(360.0))
    val bent = 0.016708634 - t * (0.000042037 + t * 0.0000001267)
    val centre = (1.914602 - t * (0.004817 + t * 0.000014)) * sin(way) + (0.019993 - t * 0.000101) * sin(2 * way) + 0.000289 * sin(3 * way)
    val moon = radians(125.04 - 1934.136 * t)
    val seen = mean + radians(centre - 0.00569 - 0.00478 * sin(moon))
    val tilt = radians(23.4392911 - t * (0.0130042 + t * (0.00000016 - t * 0.000000504)) + 0.00256 * cos(moon))
    val y = tan(tilt / 2).let { it * it }
    val ahead = y * sin(2 * mean) - 2 * bent * sin(way) + 4 * bent * y * sin(way) * cos(2 * mean) -
        y * y * sin(4 * mean) / 2 - 1.25 * bent * bent * sin(2 * way)
    return degrees(asin(sin(tilt) * sin(seen))) to 4 * degrees(ahead)
}

/** Minutes since midnight UTC when the sun is at `height(declination)` degrees, before noon for side
 * -1 and after it for 1, or at noon for 0. Null when it never is there on that day. */
private fun sunAt(day: LocalDate, latitude: Double, lon: Double, side: Int, height: (Double) -> Double): Double? {
    val lat = radians(latitude)
    var minute = 720 - 4 * lon
    repeat(5) { // the sun moves on meanwhile
        val (tilt, ahead) = sun(day, minute)
        val noon = 720 - 4 * lon - ahead
        val down = radians(tilt)
        val part = if (side == 0) 1.0 else (sin(radians(height(tilt))) - sin(lat) * sin(down)) / (cos(lat) * cos(down))
        if (part < -1 || part > 1) return null
        minute = noon + side * 4 * degrees(acos(part))
    }
    return minute
}

/** Law 24 of 2023: from the last Friday of April at 0:00 to the end of the last Thursday of October.
 * An old phone does not know it, so it is written here. */
fun egyptSummer(moment: Long): Boolean {
    val year = Instant.ofEpochSecond(moment).atOffset(ZoneOffset.UTC).year
    fun last(month: Int, day: DayOfWeek) = midnight(LocalDate.of(year, month, 1).with(TemporalAdjusters.lastInMonth(day)))
    return moment >= last(4, DayOfWeek.FRIDAY) - EGYPT * 60 && moment < last(10, DayOfWeek.THURSDAY) + 86400 - (EGYPT + 60) * 60
}
