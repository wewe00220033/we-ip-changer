package weip

import java.net.DatagramSocket
import java.time.Duration
import java.time.Instant
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.temporal.ChronoUnit

/** One device as the user sees it. */
data class Row(
    val device: Device,
    val name: String = "",
    val named: Boolean = false, // by the user
    val mine: Boolean = false,
    val guardedItself: Boolean = false,
    val new: Boolean = false,
    val cut: Rule? = null,
    val guest: Rule? = null, // online only until this ends
    val otherRule: String? = null, // the name of a rule that somebody else made for it
    val mates: List<String> = emptyList(), // all addresses that the user gave this name, its own included
    val guarded: Boolean = false, // one of these is this phone or protected
    val looksLike: String? = null, // the name of another row that may be the same device
    val daily: Daily? = null, // hours without internet every week, on the router's clock
    val resting: Boolean = false, // these hours are now
    val drifted: Boolean = false, // the clocks here changed, and the router could not be given the new hours
    val unsent: Boolean = false, // the name changed here, and the router does not know yet
    val hub: Boolean = false, // the user says that it only connects other devices
) {
    /** Where the user's name for it is. Null without such a name. */
    val nameAt get() = when {
        !named -> null
        Labels.read(device.label) == name -> NameAt.SHARED
        !unsent -> NameAt.REFUSED
        device.ruled || cut != null || guest != null || daily != null || otherRule != null -> NameAt.RULE
        device.raw.isEmpty() -> NameAt.UNSEEN
        else -> NameAt.SOON
    }
}

/** On the router, so that the computer shows it too, or why not, the most important first. */
enum class NameAt { REFUSED, RULE, UNSEEN, SOON, SHARED }

enum class Who { THESE, OTHERS, ALL }

/** Who should be offline until a moment, in seconds since 1970. */
class Wish(
    val until: Long,
    val keys: List<String> = emptyList(), // these addresses
    val people: List<String> = emptyList(), // and everything that the persons with these addresses have
    val who: Who = Who.THESE, // or everyone but this phone and the protected devices, or really everyone
    val keep: List<String> = emptyList(), // these are never among the OTHERS
    val sure: Boolean = false, // the user has said twice that protected devices are meant
)

/** What became of a `Wish`: names, and the addresses that are offline until its end. */
class Done(
    val names: List<String> = emptyList(), // cut now
    val asleep: List<String> = emptyList(), // offline all that time anyway, because of the daily hours
    val guarded: List<String> = emptyList(), // protected, and not agreed to
    val keys: List<String> = emptyList(),
    val problem: Message? = null,
)

private fun wholeMinute(time: LocalDateTime) = time.plusSeconds(30).truncatedTo(ChronoUnit.MINUTES)

data class Home(
    val rows: List<Row>,
    val clock: Clock,
    val offset: Duration, // this phone's time minus the router's
    val readAt: Long, // when `clock` was read, in seconds since 1970
    val wifi: List<WifiList> = emptyList(), // those that keep strangers out
    val wifiOff: List<WifiList> = emptyList(), // those that would, but are not in use: everybody may join
    val wifiUntil: LocalDateTime? = null, // when to use them again, on this phone's clock
    val wifiBlocks: Boolean = false, // the router keeps certain devices out instead
    val usage: Usage? = null, // who uses the network now, where that is known
    val presence: Presence? = null, // who was here when
    val here: String? = null, // the address that this phone has now, whether it is listed or not
    val logAt: Long = 0, // when the router's log was read, in seconds since 1970
) {
    /** This phone, or null while the router does not list its address. */
    val own get() = rows.firstOrNull { it.mine }

    /** The rule for the home, while there is one. */
    val cut = rows.firstNotNullOfOrNull { row -> row.cut?.takeIf { it.use == Use.HOME } }

    /** That rule has this phone in it too. */
    val allCut = rows.any { it.mine && it.cut?.use == Use.HOME }

    /** Those that it could not include, because they have a rule from the router's page. */
    val leftOut = if (cut == null) emptyList() else rows.filter { it.otherRule != null && it.cut == null && (allCut || !it.guarded) }.map { it.name }

    /** Devices that joined after everyone else was cut. */
    val outside = if (cut == null) emptyList() else others.filter { it.cut == null && it.guest == null }.map { it.name }

    /** Names of the devices that were not there last time. Nothing is done about them. */
    val strangers get() = rows.filter { it.new }.map { it.name }

    /** New ones that may be a device from before with another address, and its name. */
    val perhapsKnown get() = rows.mapNotNull { row -> row.looksLike?.takeIf { row.new && it !in strangers }?.let { row.name to it } }

    /** Those that a cut of everyone else is for, online or not. */
    val others get() = rows.filter { !it.guarded && it.otherRule == null }

    /** Those that a cut of the whole home is for. */
    val everyone get() = rows.filter { it.otherRule == null }

    /** The rows by person: a name that the user gave to several addresses is one person. */
    val people get() = rows.groupBy { it.mates }.values.toList()

    /** What is known about its traffic now. A device that is cut only talks to the router. */
    fun traffic(row: Row) = usage?.devices?.get(row.device.key).takeIf { row.device.active && row.cut == null && !row.resting }

    /** The speed of its way while somebody uses that and nobody can tell who, or null. */
    fun shared(row: Row) = traffic(row)?.takeIf { it.busy == null }?.speed

    /** What to know about it at first sight. */
    fun glance(row: Row) =
        firstSight(row.device.key, row.device.active, traffic(row)?.takeIf { it.busy == true }?.speed, shared(row), usage, presence)

    /** The same for a person, who was here when any of the devices was. */
    fun glance(rows: List<Row>): List<Glance> =
        rows.filter { it.device.active }.ifEmpty { rows }.map { glance(it) }.filter { it.isNotEmpty() }
            .minWithOrNull(
                compareBy<List<Glance>>(
                    { all -> all.first().hint.takeIf { it < Hint.LEFT } },
                    { all -> all.first().run { if (hint == Hint.BUSY || hint == Hint.AMONG) -value else value } }, // the fastest, or the latest
                ),
            ).orEmpty()

    fun row(key: String) = rows.firstOrNull { it.device.key == key }

    fun mates(row: Row) = row.mates.mapNotNull(::row)

    /** Is there a list of those who may join the router's own Wi-Fi, in use or not? */
    val hasList get() = wifi.isNotEmpty() || wifiOff.isNotEmpty()

    /** Is this address on it? Null without a list. */
    fun letsIn(key: String) = if (hasList) wifiOff.ifEmpty { wifi }.all { key in it.keys } else null

    /** Those on the Wi-Fi now that would lose it when the lists are used again. */
    val shutOut get() = if (wifiOff.isEmpty()) emptyList() else rows.filter { it.device.active && !it.device.wired && letsIn(it.device.key) == false }

    /** The end of a rule on this phone's clock, in whole minutes. */
    fun end(rule: Rule): LocalDateTime? = rule.until?.let { wholeMinute(LocalDateTime.ofInstant(Instant.ofEpochSecond(moment(it)), ZoneId.systemDefault())) }

    /** A time on the router's clock in seconds since 1970. Only what passes between the two is
     * counted, so the night when the clocks here change does not matter. */
    fun moment(there: LocalDateTime): Long = readAt + Duration.between(clock.now, there).seconds

    /** The other way round, in whole minutes. */
    fun there(moment: Long): LocalDateTime = wholeMinute(clock.now.plusSeconds(moment - readAt))

    /** Minutes to add to the router's daily hours for this phone's clock. A few minutes of
     * difference are only a clock that is not exact. */
    val zone get() = zone(clock, offset)

    /** The daily hours of a device on this phone's clock. */
    fun hours(row: Row) = row.daily?.shifted(zone)

    /** The same devices after a name, a protection or the list itself has changed. */
    fun with(book: Book) = copy(rows = named(listed(rows, book), book))

    /** The address for a MAC or an IP that the user typed. */
    fun find(written: String): String {
        val key = macKey(written)
        if (key.isNotEmpty()) return key.takeIf(::oneDevice) ?: throw AppError(Text.MAC_WRONG)
        val ip = cleanIpv4(unmarked(written))
        if (ip.isEmpty()) throw AppError(Text.MAC_WRONG)
        val found = rows.filter { it.device.ip == ip }.maxByOrNull { it.device.active } // old ones may still have it
        return found?.device?.key ?: throw AppError(Text.IP_UNKNOWN)
    }

    /** Says that two addresses are one person's. Both get one name, which nobody else has. */
    fun link(book: Book, key: String, other: String): Book {
        val keys = (row(key)?.mates ?: listOf(key)) + (row(other)?.mates ?: listOf(other))
        val taken = book.names.filterKeys { it !in keys }.values.map { it.lowercase() }
        val wanted = book.names[key] ?: book.names[other] ?: row(key)?.name ?: key
        var name = wanted
        var number = 2
        while (name.lowercase() in taken) name = "$wanted ${number++}"
        return book.rename(keys, name)
    }

    companion object {
        private const val ZONE = 15 // time zones differ by whole quarters of an hour

        internal fun zone(clock: Clock, offset: Duration) = if (clock.right) Math.round(offset.seconds / (ZONE * 60.0)).toInt() * ZONE else 0
        private val HOW = Regex("-(wireless|ethernet)$")

        /** The router adds how a device is connected, so one phone appears under two names. */
        private fun names(row: Row) = listOf(row.device.name, row.device.host)
            .filter { it.isNotEmpty() }.map { it.lowercase().replace(HOW, "") }.toSet()

        /** May these be one device? One that is online twice is two devices, perhaps of one model. And
         * the user has already said who is who by giving names, or by protecting: two phones of one
         * model have the same name on the router. */
        private fun alike(one: Row, two: Row) =
            !(one.device.active && two.device.active) && !(settled(one) && settled(two)) && names(one).any { it in names(two) }

        private fun settled(row: Row) = row.named || row.guardedItself || row.mine

        /** With everyone who has a name, so that a person's other phone is there before it joins, and
         * without those taken off the list. What a rule is about stays in sight. */
        internal fun listed(rows: List<Row>, book: Book): List<Row> {
            val there = rows.filter {
                val device = it.device
                val busy = device.active || it.cut != null || it.guest != null || it.daily != null
                // A row that is here only for its name goes when the name does.
                val real = (device.source + device.port + device.name + device.ip).isNotEmpty() || device.key in book.names
                busy || device.key !in book.hidden && real
            }
            val keys = there.map { it.device.key }.toSet()
            return there + book.names.keys.filter { it !in keys }.map { Row(Device(it)) }
        }

        /** Names and protection from the book. Rows that the user gave the same name are one person
         * with several addresses, as with a phone that uses two access points. */
        internal fun named(rows: List<Row>, book: Book): List<Row> {
            val named = rows.map {
                val key = it.device.key
                val name = book.names[key] ?: it.device.name.ifEmpty { key }
                it.copy(name = name, named = key in book.names, guardedItself = key in book.guarded, new = key in book.fresh, unsent = key in book.unsent, hub = key in book.hubs)
            }
            val groups = named.groupBy { book.names[it.device.key]?.lowercase() ?: it.device.key }
            return groups.values.flatMap { group ->
                val mates = group.map { it.device.key }
                val guarded = group.any { it.mine || it.guardedItself }
                group.map { row ->
                    val twin = named.firstOrNull { it.device.key !in mates && alike(row, it) }
                    row.copy(mates = mates, guarded = guarded, looksLike = twin?.name)
                }
            }.sortedWith(compareBy({ !it.mine }, { !it.device.active }, { it.name.lowercase() }))
        }
    }
}

/** Minutes that clocks go forward or back. Anything else is a clock that is wrong. */
private val SUMMER = 30..120

/** Who is online at home, and cutting the internet of one device, of everyone else or of all.
 *
 * It is done with time rules on the router (`Devices.kt`), so the Wi-Fi stays connected and the
 * router ends a timed cut by itself. The Windows program works with the same rules. `own` is this
 * phone's address: Android does not tell an app its MAC. */
class Control(
    private val sessions: Sessions,
    private val books: Books,
    private val own: String?,
    private val pace: Pace = Pace(),
    private val dnsAnswers: (String) -> Boolean = { answers(it, ::DatagramSocket) },
    private val ownTraffic: () -> Moved? = { null }, // what this phone has moved over the Wi-Fi
) {
    // --- reading -----------------------------------------------------------------------

    /** Everyone at home. Rules that have ended are deleted on the way, and names that changed here
     * are written to the router. */
    fun look(): Home = sessions.open { look(it, send = true) }

    /** The same list a few seconds later, while it stays on the screen. It asks only for what changes
     * that fast, and ends between two questions when it is cancelled. */
    fun follow(home: Home): Home {
        pace.stopIfCancelled()
        return sessions.open { look(it, before = home) }
    }

    /** Is this phone offline on purpose? Only reads. */
    fun isCut(): Boolean = sessions.open { session ->
        val mine = session.ask(Router::devices).firstOrNull { it.active && !own.isNullOrEmpty() && it.ip == own }?.key ?: return@open false
        val clock = session.ask(Router::clock)
        session.ask(Router::rules).any {
            val cut = it.use in listOf(Use.DEVICE, Use.HOME) && !it.ended(clock)
            mine in it.keys && it.enabled && (cut || clock.right && it.daily?.offAt(clock.now) == true)
        }
    }

    private fun look(session: Session, send: Boolean = false, before: Home? = null): Home {
        fun goOn() { if (before != null) pace.stopIfCancelled() }
        books.load() // damage is noticed before anything is done
        val clock = session.ask(Router::clock)
        val readAt = pace.moment()
        val offset = Duration.between(clock.now, LocalDateTime.ofInstant(Instant.ofEpochSecond(readAt), ZoneId.systemDefault()))
        val tidied = tidy(session, clock)
        // The open list only shows hours that are wrong, and the next whole look tries again.
        val (rules, drifted) = if (before == null) keepHours(session, clock, tidied, offset) else {
            tidied to before.rows.filter { it.drifted }.associate { it.device.key to it.daily }
        }
        goOn()
        val listed = session.ask(Router::devices).associateBy { it.key }
        goOn()
        val online = listed.values.filter { it.active }
        val mine = online.filter { !own.isNullOrEmpty() && it.ip == own }.map { it.key }.toSet()
        books.edit { it.hear(listed, mine) }
        val devices = (if (send) sendNames(session, listed, rules.flatMap { it.keys }.toSet()) else listed).toMutableMap()
        books.edit { it.meet(devices.keys.toSet(), online.map { one -> one.key }.toSet(), mine) }
        // A device that the router has forgotten can still be in a rule, and must stay visible.
        for (mac in rules.filter { it.use != null }.flatMap { it.macs }) {
            val key = macKey(mac)
            if (key.isNotEmpty()) devices.getOrPut(key) { Device(mac) }
        }
        val rows = devices.map { (key, device) ->
            val its = rules.filter { key in it.keys && it.enabled }
            val daily = its.firstNotNullOfOrNull { it.daily }
            Row(
                device,
                mine = key in mine,
                cut = its.firstOrNull { it.use == Use.DEVICE || it.use == Use.HOME },
                guest = its.firstOrNull { it.use == Use.GUEST },
                otherRule = its.firstOrNull { it.use == null }?.let { it.name.ifEmpty { "-" } },
                daily = daily,
                resting = daily != null && clock.right && daily.offAt(clock.now),
                drifted = daily != null && drifted[key] == daily,
            )
        }
        val book = books.load()
        val home = Home(Home.named(Home.listed(rows, book), book), clock, offset, readAt, here = own?.takeIf { it.isNotEmpty() })
        val whole = before?.run { home.copy(wifi = wifi, wifiOff = wifiOff, wifiUntil = wifiUntil, wifiBlocks = wifiBlocks) } ?: withWifi(session, home)
        val counted = whole.copy(usage = count(session, devices.values, mine, still(rows)))
        goOn()
        val read = before == null || logIsOld(before, counted)
        return counted.copy(presence = watch(session, counted, read), logAt = if (read) seconds() else before!!.logAt)
    }

    /** Has somebody come or gone, or was the log not read for a while? */
    private fun logIsOld(before: Home, home: Home): Boolean {
        val (old, new) = listOf(before, home).map { one -> one.rows.filter { it.device.active }.map { it.device.key }.toSet() }
        return old != new || seconds() - before.logAt !in 0 until LOG_AGE
    }

    /** Gives the router the names that changed here. The router keeps the rule of a device next to
     * its name, so while one is in a rule its name waits. Returns the devices as they are then. */
    private fun sendNames(session: Session, devices: Map<String, Device>, ruled: Set<String>): Map<String, Device> {
        val book = books.load()
        val sent = mutableMapOf<String, String>()
        val unsure = mutableSetOf<String>()
        for (key in book.unsent) {
            val device = devices[key]?.takeIf { key !in ruled && !it.ruled } ?: continue
            val name = book.names[key]
            val old = Labels.read(device.label)
            if (old == name || name == null && old.isNullOrEmpty()) {
                books.edit { it.told(key, name, device.label) }
                continue
            }
            val taken = devices.values.filter { it.key != key }.flatMap { listOf(it.label, sent[it.key].orEmpty()) }.map { it.lowercase() }.toSet()
            val label = if (name != null) Labels.write(name, taken) else Labels.writeNone(device.host, taken)
            try {
                if (label != null) session.ask { it.saveLabel(device, label) }
            } catch (e: AppError) { // the next list shows whether it arrived
                if (e.problem.text != Text.ROUTER_REFUSED) unsure += key
            }
            sent[key] = label.orEmpty()
        }
        val now = if (sent.values.any { it.isNotEmpty() }) session.ask(Router::devices).associateBy { it.key } else devices
        for (key in sent.keys) {
            // A name that the router does not take stays on this phone, and is not tried again.
            val there = now[key]?.label ?: continue
            if (key !in unsure) books.edit { it.told(key, book.names[key], there) }
        }
        return now
    }

    /** The same home, counted again a little later, which tells what goes on now. Nothing else is asked. */
    fun measure(home: Home): Home = sessions.open { session ->
        val usage = count(session, home.rows.map { it.device }, home.rows.filter { it.mine }.map { it.device.key }.toSet(), still(home.rows))
        val counted = home.copy(usage = usage ?: home.usage)
        counted.copy(presence = watch(session, counted) ?: home.presence)
    }

    /** Those that can use nothing now. */
    private fun still(rows: List<Row>) = rows.filter { it.cut != null || it.resting }.map { it.device.key }.toSet()

    private fun seconds() = pace.moment()

    /** Adds who is here to what is known from before, with the router's own log when it is read.
     * Like the counts it is only worth knowing. */
    private fun watch(session: Session, home: Home, read: Boolean = false): Presence? {
        if (session.presence != null) return session.presence
        val now = seconds()
        val log = try {
            if (read && home.clock.right) session.askOnce(Router::log)?.ifEmpty { null }?.let { readLog(it, home.clock.now, now) } else null
        } catch (e: AppError) {
            null
        }
        val sights = home.rows.associate { row ->
            row.device.key to when {
                !row.device.active -> Sight.AWAY
                home.traffic(row)?.busy == true -> Sight.BUSY
                else -> Sight.ONLINE
            }
        }
        val onAir = home.rows.filter { it.device.active && it.device.wifi }.map { it.device.key }
        try {
            session.presence = Presence.of(books.presence(), session.id).plus(now, sights, log, onAir).also { books.notePresence(it.toText(session.id)) }
        } catch (e: AppError) {
            // The list shows everything else.
        }
        return session.presence
    }

    /** Only worth knowing, so the list never fails because of it. Once is enough for a cut, which
     * reads the list before and after. */
    private fun count(session: Session, devices: Collection<Device>, mine: Set<String>, still: Set<String>): Usage? {
        if (session.usage != null) return session.usage
        try {
            val ways = session.askOnce(Router::traffic).ifEmpty { return null }
            val count = Count(seconds(), ways, ownTraffic())
            session.usage = Usage.of(books.traffic(), session.id).plus(count, devices, mine, still, books.load().hubs).also { books.noteTraffic(it.toText(session.id)) }
        } catch (e: AppError) {
            // The list shows everything else.
        }
        return session.usage
    }

    /** Extra knowledge: a router that does not tell still shows its devices. */
    private fun withWifi(session: Session, home: Home): Home {
        val lists = try {
            session.ask(Router::wifiLists).associateBy { it.id }
        } catch (e: AppError) {
            return home
        }
        val used = lists.values.filter { it.enabled }
        val kept = books.wifiOpen()
        val off = if (kept != null) {
            val left = kept.lists.filter { lists[it.id]?.enabled == false }
            if (left.size < kept.lists.size) books.noteWifiOpen(kept.copy(lists = left)) // brought back from somewhere else
            left.map { old -> lists.getValue(old.id).let { now -> if (now.macs.isEmpty()) now.copy(macs = old.macs) else now } }
        } else {
            // Turned off by the Windows program, or on the router's page. A list that kept devices
            // out must never become one that lets them in.
            lists.values.filter { used.isEmpty() && it.macs.isNotEmpty() && it.policy == WifiList.ONLY_THESE }
        }
        val until = if (off.isEmpty()) null else kept?.until
        return home.copy(wifi = used.filter { it.letsIn }, wifiOff = off, wifiUntil = until, wifiBlocks = used.any { !it.letsIn })
    }

    /** Daily hours are on the router's clock. When the clocks here go forward or back and that one
     * does not, they are written again, so that they stay the same here. Whoever does it first, this
     * app or the computer, the other one finds hours that it does not know and leaves them. Returns
     * the rules as they are then, and who still has hours that are wrong now. */
    private fun keepHours(session: Session, clock: Clock, rules: List<Rule>, offset: Duration): Pair<List<Rule>, Map<String, Daily?>> {
        if (!clock.right) return rules to emptyMap()
        val zone = Home.zone(clock, offset)
        val old = books.hours()?.let(Hours::of).orEmpty()
        val seen = mutableMapOf<String, Hours>()
        val late = mutableMapOf<Daily, List<String>>()
        val wrong = mutableMapOf<String, Daily?>()
        for (rule in rules.filter { it.use != null && it.enabled }) for (mac in rule.macs) {
            val daily = rule.daily ?: continue
            val note = old[macKey(mac)]?.takeIf { it.there == daily.written } ?: Hours(daily.written, zone)
            seen[macKey(mac)] = note
            if (rule.use != Use.DAILY || Math.abs(zone - note.zone) !in SUMMER) continue // a cut ends first
            val moved = daily.shifted(note.zone - zone)
            late[moved] = late[moved].orEmpty() + mac
            wrong[macKey(mac)] = daily
        }
        val all = wrong.size
        for ((daily, macs) in late) {
            if (!daily.possible) continue
            try {
                takeOver(session, dailyRule(macs, daily))
            } catch (e: AppError) {
                continue // the next look tries again
            }
            for (key in macs.map(::macKey)) {
                seen[key] = Hours(daily.written, zone)
                wrong -= key
            }
        }
        if (seen != old) books.noteHours(Hours.toText(seen))
        return (if (wrong.size < all) session.ask(Router::rules) else rules) to wrong
    }

    /** Deletes the rules that have ended: next week they would cut the same hours again. A guest
     * whose time is over stays offline, and daily hours stay too, so another rule takes over first. */
    private fun tidy(session: Session, clock: Clock): List<Rule> {
        val rules = session.ask(Router::rules)
        val ended = rules.filter { it.ended(clock) }
        for (rule in ended) {
            val after = when {
                rule.macs.isEmpty() -> null
                rule.use == Use.GUEST -> cutRule(Use.DEVICE, rule.macs, clock.now, null, rule.daily)
                else -> rule.daily?.let { dailyRule(rule.macs, it) }
            }
            if (after != null && save(session, after, instead = rule.id).id == rule.id) continue
            session.send { it.removeRule(rule.id) }
        }
        val closer = rules.mapNotNull { it.closer(clock) } // long cuts whose end is in sight now
        for (rule in closer) save(session, rule, instead = rule.id)
        return if (ended.isEmpty() && closer.isEmpty()) rules else session.ask(Router::rules)
    }

    // --- one device, a person, or the whole home ------------------------------------------

    /** Keeps these addresses offline for `length`, or until restored for null. For a whole person
     * pass all of `Row.mates`. `sure` is needed for this phone and for protected devices. */
    fun cut(keys: Collection<String>, length: Duration?, sure: Boolean = false): Home = sessions.open { session ->
        val home = look(session)
        cut(session, Use.DEVICE, chosen(home, keys, sure), end(home, length, LONGEST), home)
        look(session)
    }

    /** For a plan (`Plans.kt`): offline until this moment, in seconds since 1970, which the router
     * follows by itself from now on. Returns the names of those that were not yet. */
    fun cutUntil(keys: Collection<String>, until: Long, person: Boolean = false, sure: Boolean = false): List<String> {
        val wish = Wish(until, if (person) emptyList() else keys.toList(), if (person) keys.toList() else emptyList(), sure = sure)
        val done = cutBatch(listOf(wish)).first.single()
        if (done.keys.isEmpty()) done.guarded.firstOrNull()?.let { throw AppError(Text.DEVICE_GUARDED, it) }
        return done.names
    }

    /** Everything that is due now, in one login and with as few rules as possible: first ends the
     * cuts of `free`, each addresses and the moment until which they were cut, then carries out the
     * wishes. Who is cut for longer already stays so, and a guest or a device with a rule from the
     * router's own page is left alone. A protected device that was not agreed to never keeps the
     * others from being cut. Returns what became of each wish, and the devices as they are then. */
    fun cutBatch(wishes: List<Wish>, free: List<Pair<List<String>, Long>> = emptyList()): Pair<List<Done>, Home> = sessions.open { session ->
        var home = look(session)
        if (!home.clock.right && wishes.isNotEmpty()) throw AppError(Text.ROUTER_CLOCK_WRONG)
        for ((keys, until) in free) home = endPlanned(session, home, planned(home, keys, false), until)
        val last = mutableMapOf<String, Pair<LocalDateTime, Row>>() // one that is wanted twice is offline until the later end
        val done = wishes.map { wish ->
            try {
                val (end, rows, result) = sort(home, wish)
                for (row in rows) if (last[row.device.key]?.first?.isBefore(end) != false) last[row.device.key] = end to row
                result
            } catch (e: AppError) {
                Done(problem = e.problem)
            }
        }
        for ((end, rows) in last.values.groupBy({ it.first }, { it.second }).toSortedMap()) cut(session, Use.DEVICE, rows, end, home)
        done to if (last.isEmpty()) home else look(session)
    }

    /** Who of a wish has to be cut, and until when on the router's clock. */
    private fun sort(home: Home, wish: Wish): Triple<LocalDateTime, List<Row>, Done> {
        val (guarded, open) = wanted(home, wish).partition { it.guarded && !wish.sure }
        val left = Duration.between(home.clock.now, home.there(wish.until))
        val end = endOf(home.clock.now, left)
        val rows = open.filter { left.seconds >= 30 && it.otherRule == null && it.guest == null } // less is as good as over
        val there = rows.filter { it.cut != null && near(it.cut.until, end) }
        val asleep = rows.filter { it.cut == null && it.daily?.leaves(home.clock.now, end) == false }
        val cut = rows.filter { it !in there && it !in asleep && !(it.cut != null && outlasts(it.cut, end)) }
        fun names(some: List<Row>) = some.map { it.name }.distinct()
        return Triple(end, cut, Done(names(cut), names(asleep), names(guarded), (cut + there).map { it.device.key }))
    }

    private fun wanted(home: Home, wish: Wish): List<Row> = when (wish.who) {
        Who.THESE -> (planned(home, wish.keys, false) + planned(home, wish.people, true)).distinctBy { it.device.key }
        Who.ALL -> home.rows
        Who.OTHERS -> {
            if (home.rows.none { it.mine }) throw AppError(Text.OWN_DEVICE_UNKNOWN)
            home.rows.filter { !it.guarded && it.device.key !in wish.keep }
        }
    }

    /** Brings back whom a plan has cut until this moment. Every other cut stays. */
    fun endPlanned(keys: Collection<String>, until: Long, person: Boolean = false): Home = sessions.open { session ->
        val home = look(session)
        endPlanned(session, home, planned(home, keys, person), until)
    }

    private fun endPlanned(session: Session, home: Home, rows: List<Row>, until: Long): Home {
        val end = home.there(until)
        val mine = rows.filter { it.cut != null && it.cut.use == Use.DEVICE && near(it.cut.until, end) }.map { it.device.key }
        if (mine.isEmpty()) return home
        free(session, mine.toSet(), setOf(Use.DEVICE))
        return look(session)
    }

    /** The clocks of the phone and of the computer are not the same. */
    private fun near(one: LocalDateTime?, two: LocalDateTime) = one != null && Duration.between(one, two).abs() <= Duration.ofMinutes(2)

    /** The rows for these addresses, also of a device that the router has forgotten. */
    private fun planned(home: Home, keys: Collection<String>, person: Boolean): List<Row> {
        val all = if (person) keys.flatMap { home.row(it)?.mates ?: listOf(it) } else keys
        return all.distinct().map { home.row(it) ?: Row(Device(it), name = it) }
    }

    /** Guests: online for `length` and offline after it. The router ends it by itself. */
    fun welcome(keys: Collection<String>, length: Duration): Home = sessions.open { session ->
        val home = look(session)
        val rows = chosen(home, keys, false)
        rows.firstOrNull { it.daily != null }?.let { throw AppError(Text.GUEST_DAILY, it.name) }
        cut(session, Use.GUEST, rows, end(home, length), home)
        look(session)
    }

    /** Hours without internet that come back by themselves, on this phone's clock, or null for no
     * more. A cut that is under way goes on, and they wait behind it. */
    fun setDaily(keys: Collection<String>, daily: Daily?, sure: Boolean = false): Home = sessions.open { session ->
        val home = look(session)
        val rows = chosen(home, keys, sure || daily == null)
        if (daily != null && !home.clock.right) throw AppError(Text.ROUTER_CLOCK_WRONG)
        val there = daily?.shifted(-home.zone)
        if (there != null) {
            if (!there.possible) throw AppError(if (daily.possible) Text.DAILY_CLOCK else Text.DAILY_MIDNIGHT)
            rows.firstOrNull { it.guest != null }?.let { throw AppError(Text.DAILY_GUEST, it.name) }
        }
        for (group in rows.groupBy { it.cut?.id }.values) {
            val cut = group.first().cut
            val macs = group.map { it.device.mac }
            when {
                cut != null -> takeOver(session, cutRule(cut.use!!, macs, home.clock.now, cut.until, there))
                there != null -> takeOver(session, dailyRule(macs, there))
                else -> drop(session, group.map { it.device.key }.toSet(), setOf(Use.DAILY))
            }
        }
        // What the user says now counts, and nothing from before.
        books.hours()?.let { books.noteHours(Hours.toText(Hours.of(it) - keys.toSet())) }
        look(session)
    }

    private fun chosen(home: Home, keys: Collection<String>, sure: Boolean): List<Row> {
        val rows = keys.distinct().map { home.row(it) ?: throw AppError(Text.DEVICE_GONE) }
        if (rows.isEmpty()) throw AppError(Text.DEVICE_GONE)
        rows.firstOrNull { it.guarded && !sure }?.let { throw AppError(Text.DEVICE_GUARDED, it.name) }
        rows.firstOrNull { it.otherRule != null }?.let { throw AppError(Text.DEVICE_OTHER_RULE, it.name, it.otherRule!!) }
        return rows
    }

    /** Everyone except this phone and the protected devices. */
    fun cutOthers(length: Duration?) = cutHome(length) { it.others }

    /** Everyone, this phone included. The router still answers on the Wi-Fi, so it can be undone. */
    fun cutAll(length: Duration?) = cutHome(length) { it.everyone }

    private fun cutHome(length: Duration?, who: (Home) -> List<Row>): Home = sessions.open { session ->
        val home = look(session)
        if (home.rows.none { it.mine }) throw AppError(Text.OWN_DEVICE_UNKNOWN)
        val end = end(home, length)
        // Somebody who is cut for longer than this stays so.
        val rows = who(home).filterNot { it.cut?.use == Use.DEVICE && outlasts(it.cut, end) }
        if (rows.isEmpty()) throw AppError(Text.NOBODY_TO_CUT)
        cut(session, Use.HOME, rows, end, home)
        look(session)
    }

    private fun outlasts(rule: Rule, end: LocalDateTime?) = rule.until == null || end != null && rule.until.isAfter(end)

    private fun end(home: Home, length: Duration?, most: Duration = MAX_CUT): LocalDateTime? {
        if (length == null) return null
        if (length < Duration.ofMinutes(1) || length > most) throw AppError(wrongLength(most))
        if (!home.clock.right) throw AppError(Text.ROUTER_CLOCK_WRONG)
        return endOf(home.clock.now, length)
    }

    private fun cut(session: Session, use: Use, rows: List<Row>, end: LocalDateTime?, home: Home) {
        // One rule for all, and one more for each kind of daily hours among them.
        val rules = rows.groupBy({ it.daily }, { it.device.mac }).map { (daily, macs) -> cutRule(use, macs, home.clock.now, end, daily) }
        for (rule in rules) takeOver(session, rule, alone = use == Use.HOME)
        // An earlier cut of the home may have had other devices in it.
        if (use == Use.HOME) free(session, null, setOf(Use.HOME), keep = rules.map { it.name }.toSet())
    }

    /** Makes this the only rule of its devices: which of two would count is up to the router. */
    private fun takeOver(session: Session, rule: Rule, alone: Boolean = false) {
        // Daily hours need rules of their own, and the router has room for only a few.
        val instead = if (rule.daily == null) null else session.ask(Router::rules).firstOrNull { it.use != null && rule.keys.containsAll(it.keys) }
        save(session, rule, instead?.id.orEmpty(), alone)
        drop(session, rule.keys, Use.entries.toSet(), keep = setOf(rule.name))
    }

    /** Returns what was saved. It joins a rule with the same name, unless it should be `alone`, or
     * takes the place of the one with the id `instead`, which works on a router that has no room
     * for another. */
    private fun save(session: Session, rule: Rule, instead: String = "", alone: Boolean = false): Rule {
        val twin = session.ask(Router::rules).firstOrNull { it.name == rule.name }
        // Cuts with the same end share a rule: names stay different and rules are few.
        val old = if (alone) emptyList() else twin?.macs.orEmpty().filter { macKey(it) !in rule.keys }
        val full = rule.copy(id = twin?.id ?: instead, macs = old + rule.macs)
        session.send { it.saveRule(full) }
        for (check in 1..CHECKS) {
            if (session.ask(Router::rules).any(full::sameAs)) return full
            if (check < CHECKS) pace.sleep(1)
        }
        throw AppError(Text.CUT_UNCONFIRMED)
    }

    /** Ends cuts for these devices, or for all of them for null. Their daily hours go on. */
    private fun free(session: Session, keys: Set<String>?, uses: Set<Use>, keep: Set<String> = emptySet()) {
        for (rule in session.ask(Router::rules).filter { it.use in uses && it.name !in keep }) {
            val macs = rule.macs.filter { keys == null || macKey(it) in keys }
            if (rule.daily == null || macs.isEmpty()) continue
            save(session, dailyRule(macs, rule.daily), instead = if (macs.size == rule.macs.size) rule.id else "")
        }
        drop(session, keys, uses, keep)
    }

    /** Takes devices out of our rules, or all of them for null. Safe to repeat. */
    private fun drop(session: Session, keys: Set<String>?, uses: Set<Use>, keep: Set<String> = emptySet()) {
        for (round in 0..CHECKS) {
            val rules = session.ask(Router::rules)
                .filter { it.use in uses && it.name !in keep && (keys == null || it.keys.any(keys::contains)) }
            if (rules.isEmpty()) return
            if (round == CHECKS) break
            for (rule in rules) {
                val left = if (keys == null) emptyList() else rule.macs.filter { macKey(it) !in keys }
                session.send { if (left.isEmpty()) it.removeRule(rule.id) else it.saveRule(rule.copy(macs = left)) }
            }
        }
        throw AppError(Text.RESTORE_UNCONFIRMED)
    }

    /** Online again without an end, also for a guest. Daily hours stay as they are. */
    fun restore(keys: Collection<String>): Home = sessions.open { session ->
        free(session, keys.toSet(), setOf(Use.DEVICE, Use.HOME, Use.GUEST))
        look(session)
    }

    /** Ends the cut of the home. A device that was cut on its own stays cut. */
    fun restoreHome(): Home = sessions.open { session ->
        free(session, null, setOf(Use.HOME))
        look(session)
    }

    /** Ends every cut. Guests keep their time. */
    fun restoreAll(): Home = sessions.open { session ->
        free(session, null, setOf(Use.DEVICE, Use.HOME))
        look(session)
    }

    // --- the router's own Wi-Fi list -------------------------------------------------------

    /** Puts addresses on it, or takes them off, whether it is in use or not. Neither this phone, a
     * protected device nor the last entry is ever taken off. */
    fun allow(keys: Collection<String>, on: Boolean): Home = sessions.open { session ->
        val home = look(session)
        if (!home.hasList) throw AppError(Text.WIFI_OPEN)
        if (!on) {
            home.rows.firstOrNull { it.guarded && it.device.key in keys }?.let { throw AppError(Text.WIFI_GUARDED, it.name) }
            if (home.rows.none { it.mine }) throw AppError(Text.OWN_DEVICE_UNKNOWN)
        }
        val lists = home.wifi + home.wifiOff
        val changes = lists.map { it to if (on) it.plus(keys.distinct().sorted()) else it.minus(keys) }
        for ((_, new) in changes) {
            if (new.macs.size > WifiList.MOST) throw AppError(Text.WIFI_FULL, WifiList.MOST)
            if (new.macs.isEmpty()) throw AppError(Text.WIFI_LAST)
        }
        for ((old, new) in changes.filterNot { (old, new) -> new.sameAs(old) }) {
            books.keepWifi(lists)
            saveWifi(session, old, new)
            if (!new.enabled) noteOff(listOf(new), books.wifiOpen()?.until)
        }
        look(session)
    }

    /** Remembers these lists for the time when they are used again. */
    private fun noteOff(lists: List<WifiList>, until: LocalDateTime?) {
        val others = books.wifiOpen()?.lists.orEmpty().filter { old -> lists.none { it.id == old.id } }
        books.noteWifiOpen(WifiOpen(others + lists, until))
    }

    /** Lets in everybody who has the password. The router has no timer for it: `length` is only
     * for the reminder on this phone, and null means none. */
    fun openWifi(length: Duration?): Home = sessions.open { session ->
        if (length != null && (length < Duration.ofMinutes(1) || length > MAX_CUT)) throw AppError(wrongLength(MAX_CUT))
        val home = look(session)
        if (!home.hasList) throw AppError(Text.WIFI_NO_LIST)
        if (home.wifi.isNotEmpty()) books.keepWifi(home.wifi)
        // Before the router is told: a list that it forgets would otherwise be lost.
        noteOff((home.wifi + home.wifiOff).map { it.switched(false) }, length?.let { pace.clock().plus(it) })
        try {
            for (list in home.wifi) saveWifi(session, list, list.switched(false))
        } catch (e: AppError) {
            try {
                look(session) // nothing says "open" about a list that is still in use
            } catch (again: AppError) {
                // The first problem is the one to show.
            }
            throw e
        }
        look(session)
    }

    /** Lets in only the devices on the lists again. Never without this phone or a protected device
     * that is on the Wi-Fi now. */
    fun closeWifi(): Home = sessions.open { session ->
        val home = look(session)
        if (home.wifiOff.isEmpty()) throw AppError(Text.WIFI_NO_LIST)
        if (home.rows.none { it.mine }) throw AppError(Text.OWN_DEVICE_UNKNOWN)
        val locked = home.shutOut.filter { it.guarded }.map { it.name }.distinct()
        if (locked.isNotEmpty()) throw AppError(Text.WIFI_LOCKOUT, locked.joinToString(" · "))
        for (list in home.wifiOff) saveWifi(session, list, list.switched(true))
        look(session)
    }

    private fun saveWifi(session: Session, old: WifiList, new: WifiList) {
        session.send { it.saveWifiList(new) }
        fun read(id: String) = { router: Router -> router.wifiLists().firstOrNull { it.id == id } }
        val now = settled(session, read(new.id), new::became)
        if (now != null && new.became(now)) return
        if (now != null && !old.became(now)) { // somebody was lost, or the mode changed
            session.send { it.saveWifiList(old) }
            settled(session, read(old.id), old::became)
        }
        throw AppError(Text.WIFI_UNCONFIRMED)
    }

    /** What the router says once that is `fine`, or after a minute. It may not answer at all for a
     * while, because such a change can restart the Wi-Fi. */
    private fun <T> settled(session: Session, read: (Router) -> T?, fine: (T) -> Boolean): T? {
        var found: T? = null
        for (check in 0 until WIFI_CHECKS) {
            if (check > 0) pace.sleep(WIFI_PAUSE)
            found = try {
                session.ask(read)
            } catch (e: NoReply) {
                continue
            }
            if (found != null && fine(found)) break
        }
        return found
    }

    // --- the guest network, and the DNS of the home -------------------------------------------

    fun guestWifi(): GuestWifi = sessions.open { it.ask(Router::guestWifi) ?: throw AppError(Text.GUEST_WIFI_NONE) }

    /** Only its switch, never its name or password. A network that anybody could enter is never
     * turned on. */
    fun switchGuestWifi(on: Boolean) = sessions.open { session ->
        val old = session.ask(Router::guestWifi) ?: throw AppError(Text.GUEST_WIFI_NONE)
        if (on && !old.safe) throw AppError(if (old.open) Text.GUEST_WIFI_OPEN else Text.GUEST_WIFI_WEAK)
        if (old.on == on) return@open
        val new = old.switched(on)
        session.send { it.saveGuestWifi(new) }
        val now = settled(session, Router::guestWifi, new::sameAs)
        if (now != null && new.sameAs(now)) return@open
        if (on && now != null && now.on) { // on, but not as it was: nobody knows who could enter
            session.send { it.saveGuestWifi(old) }
            settled(session, Router::guestWifi) { !it.on }
        }
        throw AppError(Text.GUEST_WIFI_UNCONFIRMED)
    }

    fun homeDns(): HomeDns = sessions.open { it.ask(Router::homeDns) }

    /** Null brings back what was there before. The line of the provider and its login are not
     * touched. */
    fun setHomeDns(choice: Protective?) {
        // The whole home would lose the internet with a server that is silent.
        if (choice != null && choice.servers.none(dnsAnswers)) throw AppError(Text.DNS_SILENT)
        sessions.open { session ->
            val old = session.ask(Router::homeDns)
            if (!old.used) throw AppError(Text.DNS_UNUSED)
            if (choice == null && old.choice == null) return@open
            if (choice != null && old.choice == null) books.noteDnsBefore(old.servers)
            val new = old.with(choice?.servers ?: books.dnsBefore().orEmpty())
            if (new.sameAs(old)) return@open
            session.send { it.saveHomeDns(new) }
            val now = settled(session, Router::homeDns, new::sameAs)
            if (now != null && new.sameAs(now)) return@open
            if (now != null && !old.sameAs(now)) { // something else changed too
                session.send { it.saveHomeDns(old) }
                settled(session, Router::homeDns, old::sameAs)
            }
            throw AppError(Text.DNS_UNCONFIRMED)
        }
    }

    private companion object {
        const val CHECKS = 3 // how often to look whether the router has taken a rule
        const val WIFI_CHECKS = 12
        const val WIFI_PAUSE = 5
        const val LOG_AGE = 60 // seconds
    }
}
