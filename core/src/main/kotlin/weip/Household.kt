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
    val heard: Map<String, String> = emptyMap(), // address: its label on the router, last time
    val unsent: Set<String> = emptySet(), // the name changed here, and the router does not know yet
    val hubs: Set<String> = emptySet(), // access points and the like, which only connect other devices
) {
    /** An empty name brings back the one from the router. */
    fun rename(keys: Collection<String>, name: String): Book {
        val clean = tidyName(name)
        val changed = keys.filter { names[it].orEmpty() != clean }
        val left = copy(fresh = fresh - keys.toSet(), unsent = unsent + changed)
        if (clean.isEmpty()) return left.copy(names = names - keys.toSet())
        return left.copy(names = names + keys.associateWith { clean }, hidden = hidden - keys.toSet())
    }

    fun protect(keys: Collection<String>, on: Boolean) =
        copy(guarded = if (on) guarded + keys else guarded - keys.toSet())

    /** These only connect others. */
    fun markHub(keys: Collection<String>, on: Boolean) = copy(hubs = if (on) hubs + keys else hubs - keys.toSet())

    /** Takes devices off the list, with their names and protection. */
    fun forget(keys: Collection<String>) = keys.toSet().let {
        copy(
            names = names - it, guarded = guarded - it, known = known - it, hidden = hidden + it, fresh = fresh - it,
            unsent = unsent + (names.keys intersect it), hubs = hubs - it,
        )
    }

    /** With everyone who has the same name as one of these: they are one person. */
    private fun whole(guarded: Set<String>): Set<String> {
        val people = guarded.mapNotNull { names[it]?.lowercase() }.toSet()
        return guarded + names.filterValues { it.lowercase() in people }.keys
    }

    /** Takes over the names that were given on the computer. `found` has the devices that
     * the router knows, by their addresses. A name that changed here and is still `unsent` stays. No name from the
     * router ever ends a protection: who was protected only as part of a person is then protected
     * itself. */
    fun hear(found: Map<String, Device>, own: Set<String> = emptySet()): Book {
        val names = names.toMutableMap()
        val heard = heard.toMutableMap()
        val unsent = unsent.toMutableSet()
        for ((key, device) in found) {
            val label = device.label
            if (key in unsent || heard[key] == label) continue
            val name = Labels.read(label)
            when {
                name == "" -> names -= key
                name != null -> names[key] = name
                key !in names -> {}
                label.isEmpty() || label == device.host || key !in heard -> { // the router forgot it, or never knew
                    unsent += key
                    continue
                }
                else -> names[key] = label // typed on the router's own page
            }
            heard[key] = label
        }
        val now = names.keys.filter { names[it] != this.names[it] }.toSet()
        val next = copy(names = names, heard = heard, unsent = unsent, hidden = hidden - now)
        return next.copy(guarded = guarded + (whole(guarded + own) - next.whole(guarded + own)))
    }

    /** The router has this label now, and nothing is left to send, unless the name changed again. */
    fun told(key: String, name: String?, label: String) =
        if (names[key] == name) copy(heard = heard + (key to label), unsent = unsent - key) else this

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

    fun toText() = toJson(
        mapOf(
            "names" to names, "protected" to guarded, "known" to known, "hidden" to hidden, "fresh" to fresh,
            "heard" to heard, "unsent" to unsent, "hubs" to hubs,
        ),
    )

    companion object {
        /** Damage is reported and never read as an empty list: that would drop the protection. */
        fun of(text: String): Book = try {
            val saved = JSONObject(text)
            fun set(name: String) = saved.getJSONArray(name).let { list -> (0 until list.length()).map(list::getString).toSet() }
            fun words(name: String) = saved.getJSONObject(name).let { it.keys().asSequence().associateWith(it::getString) }
            val fresh = if (saved.has("fresh")) set("fresh") else emptySet() // since 0.4.0
            val heard = if (saved.has("heard")) words("heard") else emptyMap() // since 0.9.0
            val unsent = if (saved.has("unsent")) set("unsent") else emptySet()
            val hubs = if (saved.has("hubs")) set("hubs") else emptySet() // since 0.12.0
            Book(words("names"), set("protected"), set("known"), set("hidden"), fresh, heard, unsent, hubs)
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

/** Daily hours on the router when they were last seen, and the minutes to add to them then for this
 * phone's clock. The router's clock has no summer time, so this tells which hours the user meant when
 * the clocks here change. */
data class Hours(val there: String, val zone: Int) {
    companion object {
        /** Damage only means "nothing known": the hours that are found next count as the right ones. */
        fun of(text: String): Map<String, Hours> = try {
            val saved = JSONObject(text)
            saved.keys().asSequence().associateWith { key -> saved.getJSONArray(key).let { Hours(it.getString(0), it.getInt(1)) } }
        } catch (e: JSONException) {
            emptyMap()
        }

        fun toText(seen: Map<String, Hours>) = toJson(seen.mapValues { (_, one) -> listOf(one.there, one.zone) })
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

    /** What `Hours` has written, by the addresses of the devices. */
    fun hours(): String?

    fun noteHours(text: String)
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
