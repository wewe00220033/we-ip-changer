package weip

import java.time.LocalDate
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** When the prayers are. The Windows program must work out exactly the same. */
class PrayersTest {
    private val vectors = JSONObject(javaClass.getResource("/prayer_vectors.json")!!.readText())
    private fun JSONArray.all() = (0 until length()).map(::get)

    private fun place(saved: JSONObject) = Place(
        if (saved.has("city")) City.entries.firstOrNull { it.name.lowercase() == saved.getString("city") } else City.CAIRO,
        saved.optDouble("lat", 0.0), saved.optDouble("lon", 0.0),
        Method.entries.first { it.name.lowercase() == saved.optString("method", "egypt") }, saved.optInt("asr", 1), saved.optBoolean("ramadan"),
        Summer.entries.first { it.name.lowercase() == saved.optString("summer", "auto") },
        saved.optJSONArray("adjust")?.all()?.map { it as Int } ?: List(5) { 0 },
    )

    @Test fun `the same as on the computer to the second`() {
        val shape = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm")
        var count = 0
        for (case in vectors.getJSONArray("cases").objects()) {
            val place = place(case.getJSONObject("place"))
            val days = case.getJSONObject("days")
            for (day in days.keys()) {
                val (moments, guessed, walls) = days.getJSONArray(day).all()
                val found = place.times(LocalDate.parse(day))
                val label = "${case.getJSONObject("place")} $day"
                assertEquals(label, (moments as JSONArray).all().map { (it as? Number)?.toLong() }, Sky.entries.map { found.at[it] })
                assertEquals(label, (guessed as JSONArray).all(), found.guessed.map { it.id }.sorted())
                if (walls is JSONArray) assertEquals(label, walls.all(), Sky.entries.map { place.wall(found.at.getValue(it)).format(shape) })
                count++
            }
        }
        assertEquals(97, count)
    }

    @Test fun `the same cities and the same clocks`() {
        val cities = vectors.getJSONObject("cities")
        assertEquals(cities.keys().asSequence().toList().sorted(), City.entries.map { it.name.lowercase() }.sorted())
        for (city in City.entries) assertEquals(listOf(city.lat, city.lon), cities.getJSONArray(city.name.lowercase()).all().map { (it as Number).toDouble() })
        for (one in vectors.getJSONArray("clocks").all()) {
            val (day, minute, moment) = (one as JSONArray).all()
            assertEquals((moment as Number).toLong(), Place().at(LocalDate.parse(day as String), minute as Int))
        }
    }

    @Test fun `a minute from the official times of Cairo at most`() {
        val official = mapOf(
            "2026-12-28" to listOf("05:17", "06:50", "11:56", "14:45", "17:03", "18:26"),
            "2026-06-21" to listOf("04:08", "05:54", "12:57", "16:32", "19:59", "21:33"),
        )
        for ((day, times) in official) {
            val found = Place().times(LocalDate.parse(day)).at.values.map { Place().wall(it) }
            times.zip(found) { said, is_ ->
                assertTrue("$day $said $is_", java.time.Duration.between(LocalDateTime.parse("${day}T$said"), is_).abs().toMinutes() <= 1)
            }
        }
    }

    @Test fun `the nights of the law`() {
        for ((year, begin, end) in listOf(Triple(2026, "04-24", "10-29"), Triple(2027, "04-30", "10-28"), Triple(2030, "04-26", "10-31"))) {
            val first = LocalDate.parse("$year-$begin").toEpochDay() * 86400 - 2 * 3600
            assertFalse(egyptSummer(first - 1))
            assertTrue(egyptSummer(first))
            val last = (LocalDate.parse("$year-$end").toEpochDay() + 1) * 86400 - 3 * 3600
            assertTrue(egyptSummer(last - 1))
            assertFalse(egyptSummer(last))
        }
    }

    @Test fun `far in the north`() {
        val oslo = Place(null, 59.9, 10.75, Method.MWL).times(LocalDate.of(2026, 6, 21))
        assertEquals(setOf(Sky.FAJR, Sky.ISHA), oslo.guessed)
        assertEquals(oslo.at.values.sorted(), oslo.at.values.toList())
        val pole = Place(null, 78.0, 15.0)
        assertEquals(setOf(Sky.DHUHR, Sky.ASR), pole.times(LocalDate.of(2026, 6, 21)).at.keys)
        assertNull(pole.times(LocalDate.of(2026, 12, 21)).at[Sky.MAGHRIB])
        for (lat in listOf(90.0, -90.0, 66.5, 0.0)) for (month in 1..12) Place(null, lat, 180.0).times(LocalDate.of(2026, month, 15))
    }
}
