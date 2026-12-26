package weip

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.time.LocalDateTime

/** One line without signs that nobody sees, so that the same name is the same person. */
internal fun tidyName(name: String) = unmarked(name).trim().split(Regex("\\s+")).joinToString(" ")

/** What this phone remembers about the devices at home: the user's own choices. */
data class Book(
    val names: Map<String, String> = emptyMap(), // address: the user's own name for it
    val guarded: Set<String> = emptySet(),
    val known: Set<String> = emptySet(), // every address ever seen
    val hidden: Set<String> = emptySet(), // taken off the list, until the device comes back
    val fresh: Set<String> = emptySet(), // seen for the first time, and the user has not said "I know them" yet
) {
    /** An empty name brings back the one from the router. */
    fun rename(keys: Collection<String>, name: String): Book {
        val clean = tidyName(name)
        val left = copy(fresh = fresh - keys.toSet())
        if (clean.isEmpty()) return left.copy(names = names - keys.toSet())
        return left.copy(names = names + keys.associateWith { clean }, hidden = hidden - keys.toSet())
    }

    fun protect(keys: Collection<String>, on: Boolean) =
        copy(guarded = if (on) guarded + keys else guarded - keys.toSet())

    /** Takes devices off the list, with their names and protection. */
    fun forget(keys: Collection<String>) = keys.toSet().let {
        copy(names = names - it, guarded = guarded - it, known = known - it, hidden = hidden + it, fresh = fresh - it)
    }

    /** The user has seen the new devices. */
    fun greet() = copy(fresh = emptySet())

    /** With these devices remembered, compared with the list from last time. New ones stay marked
     * until `greet`; the very first time all are new, so none counts, and neither does this phone.
     * One that the router forgets before the user has seen it is forgotten here too, and would be
     * new again. One that is back online is on the list again. */
    fun meet(keys: Set<String>, online: Set<String>, own: Set<String> = emptySet()): Book {
        val still = hidden - online
        val new = keys.filter { it !in known && it !in still }
        val waiting = if (known.isEmpty()) emptySet() else fresh + new
        val strange = waiting.filter { it in keys && it !in own && it !in names && it !in guarded }
        return copy(known = known - (fresh - keys) + new, hidden = still, fresh = strange.toSet())
    }

    fun toText() = toJson(mapOf("names" to names, "protected" to guarded, "known" to known, "hidden" to hidden, "fresh" to fresh))

    companion object {
        /** Damage is reported and never read as an empty list: that would drop the protection. */
        fun of(text: String): Book = try {
            val saved = JSONObject(text)
            fun set(name: String) = saved.getJSONArray(name).let { list -> (0 until list.length()).map(list::getString).toSet() }
            val names = saved.getJSONObject("names")
            val fresh = if (saved.has("fresh")) set("fresh") else emptySet() // since 0.4.0
            Book(names.keys().asSequence().associateWith(names::getString), set("protected"), set("known"), set("hidden"), fresh)
        } catch (e: JSONException) {
            throw AppError(Text.BOOK_DAMAGED)
        }
    }
}

/** The Wi-Fi is open to everybody. `lists` let in only their own devices before, and should again
 * `until` then. */
data class WifiOpen(val lists: List<WifiList>, val until: LocalDateTime? = null) {
    fun toText() = toJson(
        mapOf(
            "until" to until?.toString().orEmpty(),
            "lists" to lists.map { mapOf("id" to it.id, "band" to it.band, "policy" to it.policy, "macs" to it.macs) },
        ),
    )

    companion object {
        /** Null for a damaged file: the router usually keeps the lists itself. */
        fun of(text: String): WifiOpen? = try {
            val saved = JSONObject(text)
            val lists = saved.getJSONArray("lists").objects().map {
                val macs = it.getJSONArray("macs")
                WifiList(it.getString("id"), it.getString("band"), false, it.getInt("policy"), (0 until macs.length()).map(macs::getString))
            }
            WifiOpen(lists, saved.getString("until").takeIf { it.isNotEmpty() }?.let { LocalDateTime.parse(it) })
        } catch (e: JSONException) {
            null
        } catch (e: java.time.DateTimeException) {
            null
        } catch (e: AppError) {
            null
        }
    }
}

/** Where the book is kept. */
interface Books {
    fun load(): Book
    fun save(book: Book)

    /** The lists as they were before a change, to type them in again if a router loses them. */
    fun keepWifi(lists: List<WifiList>)

    /** Null while the lists are in use, or when somebody else turned them off. */
    fun wifiOpen(): WifiOpen?

    /** Without any lists, the Wi-Fi is no longer open. */
    fun noteWifiOpen(open: WifiOpen)

    /** What the router told the home before a protective DNS was chosen: two addresses, none when
     * it chose by itself, and null when that is not known here. */
    fun dnsBefore(): List<String>?

    fun noteDnsBefore(servers: List<String>)

    /** The counts of the last day, as `Usage` writes them. */
    fun traffic(): String?

    fun noteTraffic(text: String)

    /** When the devices were here, as `Presence` writes it. */
    fun presence(): String?

    fun notePresence(text: String)
}

/** Null for a damaged note, which counts as unknown. */
fun readServers(text: String): List<String>? = try {
    val saved = org.json.JSONArray(text)
    (0 until saved.length()).map(saved::getString).takeIf { it.size == 0 || it.size == 2 }
} catch (e: JSONException) {
    null
}

/** One change at a time: the screen and a job may both have one. */
fun Books.edit(change: (Book) -> Book) = synchronized(Books::class.java) {
    val old = load()
    val new = change(old)
    if (new != old) save(new)
}

internal fun JSONArray.objects() = (0 until length()).map { optJSONObject(it) ?: throw AppError(Text.REPLY_UNREADABLE) }
