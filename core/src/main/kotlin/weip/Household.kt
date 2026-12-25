package weip

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/** What this phone remembers about the devices at home: the user's own choices. */
data class Book(
    val names: Map<String, String> = emptyMap(), // address: the user's own name for it
    val guarded: Set<String> = emptySet(),
    val known: Set<String> = emptySet(), // every address ever seen
    val hidden: Set<String> = emptySet(), // taken off the list, until the device comes back
) {
    /** An empty name brings back the one from the router. */
    fun rename(keys: Collection<String>, name: String): Book {
        val clean = name.trim().split(Regex("\\s+")).joinToString(" ")
        if (clean.isEmpty()) return copy(names = names - keys.toSet())
        return copy(names = names + keys.associateWith { clean }, hidden = hidden - keys.toSet())
    }

    fun protect(keys: Collection<String>, on: Boolean) =
        copy(guarded = if (on) guarded + keys else guarded - keys.toSet())

    /** Takes devices off the list, with their names and protection. */
    fun forget(keys: Collection<String>) = keys.toSet().let {
        copy(names = names - it, guarded = guarded - it, known = known - it, hidden = hidden + it)
    }

    /** With these devices remembered. One that is back online is on the list again. */
    fun meet(keys: Collection<String>, online: Set<String>): Book {
        val still = hidden - online
        return copy(known = known + keys.filter { it !in still }, hidden = still)
    }

    fun toText() = toJson(mapOf("names" to names, "protected" to guarded, "known" to known, "hidden" to hidden))

    companion object {
        /** Damage is reported and never read as an empty list: that would drop the protection. */
        fun of(text: String): Book = try {
            val saved = JSONObject(text)
            fun set(name: String) = saved.getJSONArray(name).let { list -> (0 until list.length()).map(list::getString).toSet() }
            val names = saved.getJSONObject("names")
            Book(names.keys().asSequence().associateWith(names::getString), set("protected"), set("known"), set("hidden"))
        } catch (e: JSONException) {
            throw AppError(Text.BOOK_DAMAGED)
        }
    }
}

/** Where the book is kept. */
interface Books {
    fun load(): Book
    fun save(book: Book)

    /** The lists as they were before a change, to type them in again if a router loses them. */
    fun keepWifi(lists: List<WifiList>)
}

fun Books.edit(change: (Book) -> Book) {
    val old = load()
    val new = change(old)
    if (new != old) save(new)
}

internal fun JSONArray.objects() = (0 until length()).map { optJSONObject(it) ?: throw AppError(Text.REPLY_UNREADABLE) }
