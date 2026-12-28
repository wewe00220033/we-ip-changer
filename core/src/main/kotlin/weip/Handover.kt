package weip

import java.util.Base64
import org.json.JSONException
import org.json.JSONObject

/** The user's choices on the computer. Its page for phones hands them over in a link, so any website
 * could make one up: it is read strictly, shown before it is kept, and can only add. Only plans can
 * also be stopped, which brings the internet back and never cuts it. */
class Handover(
    val names: Map<String, String>,
    val guarded: Set<String>,
    val hubs: Set<String> = emptySet(),
    val plans: List<Plan> = emptyList(),
    val stopped: List<String> = emptyList(), // the ids of plans that were stopped there
    val from: String? = null, // where the page is, such as http://192.168.1.5:8080
    val prayers: PrayerBook? = null, // null from a program before 0.18.0, or when the link had no room
    val key: String? = null, // for `Computer`
) {

    /** What it changes, in words for the user, sorted: the list itself has no order. */
    class News(
        val named: List<String>, // for addresses without a name so far
        val renamed: List<Pair<String, String>>, // the name so far, and the new one
        val guarded: List<String>, // names, or addresses without one
        val hubs: List<String> = emptyList(),
    ) {
        val isEmpty get() = named.isEmpty() && renamed.isEmpty() && guarded.isEmpty() && hubs.isEmpty()
    }

    fun news(old: Book): News {
        val book = old.take(this)
        val changed = names.keys.filter { old.names[it] != book.names[it] }
        return News(
            changed.filter { it !in old.names }.map(book.names::getValue).distinct().sorted(),
            changed.filter { it in old.names }.map { old.names.getValue(it) to book.names.getValue(it) }.distinct().sortedBy { it.first },
            (guarded - old.guarded).map { book.names[it] ?: it }.distinct().sorted(),
            (hubs - old.hubs).map { book.names[it] ?: it }.distinct().sorted(),
        )
    }

    companion object {
        private const val MOST = 100_000 // characters: hundreds of devices
        private const val LONGEST = 200

        fun of(packed: String?): Handover = try {
            if (packed == null || packed.length > MOST) throw AppError(Text.HANDOVER_DAMAGED)
            val saved = JSONObject(String(Base64.getUrlDecoder().decode(packed), Charsets.UTF_8))
            if (saved.getInt("v") != 1) throw AppError(Text.HANDOVER_DAMAGED)
            val names = saved.getJSONObject("names")
            val guarded = saved.getJSONArray("protected")
            Handover(
                names.keys().asSequence().associate { address(it) to name(names.get(it)) },
                addresses(guarded),
                if (saved.has("hubs")) addresses(saved.getJSONArray("hubs")) else emptySet(), // since 0.17.0 of the program
                if (saved.has("plans")) saved.getJSONArray("plans").objects().map { Plan.read(it) ?: throw AppError(Text.HANDOVER_DAMAGED) } else emptyList(),
                if (saved.has("stopped")) saved.getJSONArray("stopped").let { list -> (0 until list.length()).map { id(list.get(it)) } } else emptyList(),
                saved.optString("from").takeIf { it.startsWith(HTTP) && isHome(it.removePrefix(HTTP)) },
                saved.optJSONObject("prayers")?.let(PrayerBook::read),
                saved.optString("pass").takeIf { KEY.matches(it) },
            )
        } catch (e: JSONException) {
            throw AppError(Text.HANDOVER_DAMAGED)
        } catch (e: IllegalArgumentException) {
            throw AppError(Text.HANDOVER_DAMAGED)
        }

        /** Opens the page of the computer with what this phone has. No server sees what is behind the #. */
        fun back(from: String, agenda: Agenda, hubs: Set<String>, prayers: PrayerBook = PrayerBook()): String {
            val text = toJson(
                mapOf("plans" to agenda.plans.map { it.toMap() }, "stopped" to agenda.stopped, "hubs" to hubs, "prayers" to prayers.toMap()),
            )
            return "$from/#take=" + Base64.getUrlEncoder().withoutPadding().encodeToString(text.toByteArray())
        }

        private const val HTTP = "http://"
        private val KEY = Regex("[0-9a-f]{64}")

        private fun addresses(list: org.json.JSONArray) = (0 until list.length()).map { address(list.get(it)) }.toSet()

        private fun id(value: Any) = (value as? String)?.takeIf { it.length in 1..40 } ?: throw AppError(Text.HANDOVER_DAMAGED)

        private fun address(value: Any) = macKey(value as? String).takeIf(::oneDevice) ?: throw AppError(Text.HANDOVER_DAMAGED)

        private fun name(value: Any) = tidyName(value as? String ?: "").takeIf { it.length in 1..LONGEST } ?: throw AppError(Text.HANDOVER_DAMAGED)
    }
}

/** With the names from the computer. Everything else here stays, and no protection is taken away. */
fun Book.take(given: Handover): Book {
    val named = given.names.entries.groupBy({ it.value }, { it.key }).entries.fold(this) { book, (name, keys) -> book.rename(keys, name) }
    return named.copy(guarded = guarded + given.guarded, hubs = hubs + given.hubs, fresh = named.fresh - given.guarded)
}
