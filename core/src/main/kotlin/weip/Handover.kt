package weip

import java.util.Base64
import org.json.JSONException
import org.json.JSONObject

/** The user's choices on the computer. Its page for phones hands them over in a link, so any website
 * could make one up: it is read strictly, shown before it is kept, and can only add. */
class Handover(val names: Map<String, String>, val guarded: Set<String>) {
    val isEmpty get() = names.isEmpty() && guarded.isEmpty()

    /** What it changes, in words for the user, sorted: the list itself has no order. */
    class News(
        val named: List<String>, // for addresses without a name so far
        val renamed: List<Pair<String, String>>, // the name so far, and the new one
        val guarded: List<String>, // names, or addresses without one
    ) {
        val isEmpty get() = named.isEmpty() && renamed.isEmpty() && guarded.isEmpty()
    }

    fun news(old: Book): News {
        val book = old.take(this)
        val changed = names.keys.filter { old.names[it] != book.names[it] }
        return News(
            changed.filter { it !in old.names }.map(book.names::getValue).distinct().sorted(),
            changed.filter { it in old.names }.map { old.names.getValue(it) to book.names.getValue(it) }.distinct().sortedBy { it.first },
            (guarded - old.guarded).map { book.names[it] ?: it }.distinct().sorted(),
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
                (0 until guarded.length()).map { address(guarded.get(it)) }.toSet(),
            )
        } catch (e: JSONException) {
            throw AppError(Text.HANDOVER_DAMAGED)
        } catch (e: IllegalArgumentException) {
            throw AppError(Text.HANDOVER_DAMAGED)
        }

        private fun address(value: Any) = macKey(value as? String).takeIf(::oneDevice) ?: throw AppError(Text.HANDOVER_DAMAGED)

        private fun name(value: Any) = tidyName(value as? String ?: "").takeIf { it.length in 1..LONGEST } ?: throw AppError(Text.HANDOVER_DAMAGED)
    }
}

/** With the names from the computer. Everything else here stays, and no protection is taken away. */
fun Book.take(given: Handover): Book {
    val named = given.names.entries.groupBy({ it.value }, { it.key }).entries.fold(this) { book, (name, keys) -> book.rename(keys, name) }
    return named.copy(guarded = guarded + given.guarded, fresh = named.fresh - given.guarded)
}
