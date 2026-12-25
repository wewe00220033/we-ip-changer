package weip

/** How to log in, saved once it has worked. */
class Login(
    val host: String,
    val user: String,
    val password: String,
    val fingerprint: String?,
    val model: String = ROUTERS.first().id,
) {
    override fun toString() = "Login($host)" // never the password
}

/** Where the login is kept. The app encrypts it with a key that cannot leave the phone. */
interface Logins {
    fun load(): Login?
    fun save(login: Login)
    fun forget()
}

data class Limits(
    val attempts: Int = 4,
    val requestSeconds: Int = 10,
    val dropSeconds: Int = 30,
    val returnSeconds: Int = 120,
    val confirmSeconds: Int = 45,
    val rebootDropSeconds: Int = 60,
    val rebootBackSeconds: Int = 420,
)

/** Seconds of quiet after an attempt that did not change the address, longer each time: WE often
 * keeps an address for the same line for a while. The last one repeats. */
val PAUSES = listOf(30, 60, 180)

/** `tries` has the result of each reconnect. */
data class Outcome(val before: String, val after: String?, val tries: List<Try>) {
    val changed get() = tries.last() == Try.CHANGED
    val reason get() = when (tries.last()) {
        Try.CHANGED -> Text.RESULT_CHANGED
        Try.SAME -> Text.RESULT_SAME
        Try.CGNAT -> Text.RESULT_CGNAT
        Try.UNCONFIRMED, Try.FAILED -> Text.RESULT_UNCONFIRMED
    }
}

/** What can be told without a login, in one sentence. */
data class Health(val host: String, val router: Boolean, val seen: PublicIp) {
    val message get() = when {
        seen.warp -> Message(Text.WARP_ON)
        seen.online && !router -> Message(Text.HEALTH_NO_ROUTER, host)
        seen.ip != null -> Message(Text.HEALTH_GOOD, seen.ip)
        seen.online -> Message(Text.HEALTH_UNSURE)
        router -> Message(Text.HEALTH_NO_INTERNET)
        else -> Message(Text.HEALTH_NOTHING)
    }
}

data class Status(val connections: List<Connection>, val public: PublicIp) {
    val active = connections.firstOrNull { it.online && it.carriesInternet }

    /** What matters to the user, the active connection first. Everything when none is active. */
    val shown = if (active == null) connections else listOf(active) + connections.filter { it.online && it != active }
    val hidden = connections.size - shown.size
}

/** Everything the app can do, without knowing how it is shown. `emit` receives the progress, and
 * `record` how a run to change the address went, also one that broke off. `countdown` is called
 * every second while the next attempt waits, and with 0 in the end. */
class Changer(
    private val logins: Logins,
    private val net: Net,
    private val lookup: Lookup,
    private val limits: Limits = Limits(),
    private val pace: Pace = Pace(),
    private val routers: List<RouterModel> = ROUTERS,
    private val emit: (Message) -> Unit = {},
    private val record: (Outcome) -> Unit = {},
    private val countdown: (Int) -> Unit = {},
) {
    private fun say(text: Text, vararg args: Any) = emit(Message(text, *args))

    private val sessions = Sessions(logins, net, limits, routers, emit)

    /** Try the login once and save it only if it works. */
    fun link(host: String, user: String, password: String, model: RouterModel = routers.first()) {
        if (password.isEmpty()) throw AppError(Text.PASSWORD_EMPTY)
        if (!isHome(host)) throw AppError(Text.HOST_NOT_LOCAL, host) // the login must never leave the house
        val router = model.open(host, null, net, limits.requestSeconds)
        try {
            router.login(user, password)
        } finally {
            router.logout()
        }
        logins.save(Login(host, user, password, router.fingerprint, model.id))
        say(Text.SETUP_DONE)
    }

    fun status(known: PublicIp? = null) = Status(sessions.open { it.ask(Router::connections) }, known ?: lookup.ask())

    /** Does the router answer, does the internet work, and what is the address? */
    fun health(): Health {
        val login = logins.load()
        val host = login?.host ?: routers.first().defaultHost
        return Health(host, answers(host, login), lookup.ask())
    }

    /** The address where the phone's network says that the router is, when it is not at `host`. */
    fun elsewhere(host: String, gateway: String?): String? {
        if (gateway == null || gateway == host || !isHome(gateway) || answers(host)) return null
        return gateway.takeIf { answers(it) }
    }

    /** Opens only the login page. */
    private fun answers(host: String, login: Login? = null) = try {
        val model = routers.firstOrNull { it.id == login?.model } ?: routers.first()
        model.open(host, login?.fingerprint, net, PROBE_SECONDS).probe()
        true
    } catch (e: AppError) {
        if (e.problem.text == Text.CERTIFICATE_CHANGED) throw e
        false
    }

    /** Dial until the public IP is proven to be different.
     *
     * Only an address that did not change is tried again. A refused login ends everything at once,
     * because three wrong passwords lock the router. */
    fun change(): Outcome {
        logins.load() ?: throw AppError(Text.NOT_LINKED)
        say(Text.CHECKING_IP)
        val before = confirmedIp(0) ?: throw AppError(Text.IP_UNKNOWN_BEFORE)
        say(Text.IP_NOW, before)
        val tries = mutableListOf<Try>()
        var after: String? = null
        try {
            for (number in 1..limits.attempts) {
                try {
                    if (tries.isNotEmpty()) coolDown(number)
                } catch (e: Cancelled) {
                    break // the attempts so far still have a result
                }
                // Logged out during the pause, so that the router's own page stays free.
                after = sessions.open { attempt(it, number, before, tries) }
                if (tries.last() == Try.CHANGED) break
            }
        } finally {
            if (tries.isNotEmpty()) record(Outcome(before, after.takeIf { tries.last() != Try.FAILED }, tries.toList()))
        }
        return Outcome(before, after, tries.toList())
    }

    private fun coolDown(number: Int) {
        val seconds = PAUSES[minOf(number - 2, PAUSES.size - 1)]
        say(Text.COOLING_DOWN, seconds, number, limits.attempts)
        try {
            for (left in seconds downTo 1) {
                countdown(left)
                pace.sleep(1)
            }
        } finally {
            countdown(0)
        }
    }

    /** One reconnect, judged by the public address and not by what the router says. */
    private fun attempt(session: Session, number: Int, before: String, tries: MutableList<Try>): String? {
        val target = pick(session.ask(Router::connections))
        if (tries.isEmpty()) say(Text.CONNECTION, target.name, target.ipv4)
        say(Text.ATTEMPT, number, limits.attempts)
        pace.stopIfCancelled()
        tries += Try.FAILED // until the address is known
        val now = redial(session, target)
        say(Text.CHECKING_IP)
        val after = confirmedIp(limits.confirmSeconds)
        tries[tries.size - 1] = when {
            after == null -> Try.UNCONFIRMED
            after != before -> Try.CHANGED
            now.kind == Kind.CGNAT && now.ipv4 != target.ipv4 -> Try.CGNAT
            else -> Try.SAME
        }
        if (after == null) say(Text.IP_UNCONFIRMED) else if (after == before) say(Text.IP_SAME, after)
        return after
    }

    /** One reconnect. Returns the connection once it is back. */
    private fun redial(session: Session, connection: Connection): Connection {
        try {
            session.ask { it.pppReset(connection.id) }
        } catch (e: NoReply) {
            say(Text.NO_REPLY_CHECKING) // it may have worked, and a repeat could drop the new session
        }
        val dropped = wait(session, connection.id, limits.dropSeconds, 1) { !it.online || it.ipv4 != connection.ipv4 }
        say(if (dropped == null) Text.DROP_NOT_SEEN else Text.DROPPED)
        val back = wait(session, connection.id, limits.returnSeconds, 2) { it.online } ?: bringBack(session, connection)
        say(Text.BACK_ONLINE, back.ipv4)
        return back
    }

    /** The line stayed down after our command, so undo it: send Connect once ourselves. */
    private fun bringBack(session: Session, connection: Connection): Connection {
        say(Text.BRINGING_BACK)
        session.send { it.connect(connection.id) }
        return wait(session, connection.id, limits.returnSeconds, 2) { it.online }
            ?: throw AppError(Text.DID_NOT_COME_BACK, 2 * limits.returnSeconds)
    }

    private fun wait(session: Session, id: String, seconds: Int, every: Int, done: (Connection) -> Boolean): Connection? {
        val deadline = pace.now() + seconds
        while (pace.now() < deadline) {
            pace.sleep(every)
            val connections = try {
                session.ask(Router::connections)
            } catch (e: NoReply) {
                continue // busy dialing
            }
            connections.firstOrNull { it.id == id }?.takeIf(done)?.let { return it }
        }
        return null
    }

    private fun confirmedIp(seconds: Int): String? {
        val deadline = pace.now() + seconds
        while (true) {
            val found = lookup.ask()
            if (found.warp) throw AppError(Text.WARP_ON)
            if (found.ip != null || pace.now() >= deadline) return found.ip
            pace.sleep(3)
        }
    }

    /** Only ever on the user's own request. Waits until the router answers again. */
    fun reboot(): Text {
        val login = logins.load() ?: throw AppError(Text.NOT_LINKED)
        sessions.open { session ->
            pace.stopIfCancelled()
            try {
                session.ask(Router::reboot)
            } catch (e: NoReply) {
                // It often restarts before answering.
            }
        }
        say(Text.REBOOTING)
        return try {
            when {
                !waitFor(false, login, limits.rebootDropSeconds) -> Text.REBOOT_UNSEEN
                !waitFor(true, login, limits.rebootBackSeconds) -> throw AppError(Text.REBOOT_NOT_BACK, limits.rebootBackSeconds / 60)
                else -> Text.REBOOT_DONE
            }
        } catch (e: Cancelled) {
            Text.REBOOTING // only the waiting can be stopped
        }
    }

    private fun waitFor(answering: Boolean, login: Login, seconds: Int): Boolean {
        val deadline = pace.now() + seconds
        while (pace.now() < deadline) {
            pace.sleep(3)
            if (answers(login.host, login) == answering) return true
        }
        return false
    }

    private companion object {
        const val PROBE_SECONDS = 4
    }
}
