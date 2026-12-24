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
    val attempts: Int = 3,
    val pauseSeconds: Int = 10,
    val requestSeconds: Int = 10,
    val dropSeconds: Int = 30,
    val returnSeconds: Int = 120,
    val confirmSeconds: Int = 45,
)

data class Outcome(val changed: Boolean, val before: String, val after: String?, val attempts: Int, val reason: Text)

data class Status(val connections: List<Connection>, val public: PublicIp) {
    val active = connections.firstOrNull { it.online && it.carriesInternet }

    /** What matters to the user, the active connection first. Everything when none is active. */
    val shown = if (active == null) connections else listOf(active) + connections.filter { it.online && it != active }
    val hidden = connections.size - shown.size
}

/** Everything the app can do, without knowing how it is shown. `emit` receives the progress. */
class Changer(
    private val logins: Logins,
    private val net: Net,
    private val lookup: Lookup,
    private val limits: Limits = Limits(),
    private val pace: Pace = Pace(),
    private val routers: List<RouterModel> = ROUTERS,
    private val emit: (Message) -> Unit = {},
) {
    private fun say(text: Text, vararg args: Any) = emit(Message(text, *args))

    /** A logged-in router. It is always logged out at the end, whatever happens. */
    private inner class Session(private val login: Login) {
        private val model = routers.firstOrNull { it.id == login.model } ?: throw AppError(Text.SAVED_UNREADABLE)
        private val router = model.open(login.host, login.fingerprint, net, limits.requestSeconds)
        private var renewals = 2

        fun signIn() = try {
            router.login(login.user, login.password)
        } catch (e: LoginRefused) {
            if (!e.wrongPassword) throw e
            logins.forget() // trying it again next time would soon lock the router
            throw AppError(Text.SAVED_WRONG)
        }

        fun close() {
            if (!router.logout() && !router.logout()) say(Text.LOGOUT_UNCONFIRMED)
        }

        /** If the login had ended, log in and run the action again. */
        fun <T> ask(action: (Router) -> T): T {
            while (true) {
                try {
                    return action(router)
                } catch (e: SessionExpired) {
                    if (renewals-- <= 0) throw e
                    say(Text.SESSION_RENEWED)
                    signIn()
                }
            }
        }
    }

    private fun <T> session(work: (Session) -> T): T {
        val session = Session(logins.load() ?: throw AppError(Text.NOT_LINKED))
        try {
            session.signIn()
            return work(session)
        } finally {
            session.close()
        }
    }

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

    fun status() = Status(session { it.ask(Router::connections) }, lookup.ask())

    /** Dial until the public IP is proven to be different. */
    fun change(): Outcome {
        logins.load() ?: throw AppError(Text.NOT_LINKED)
        say(Text.CHECKING_IP)
        val before = confirmedIp(0) ?: throw AppError(Text.IP_UNKNOWN_BEFORE)
        say(Text.IP_NOW, before)
        return session { session ->
            val target = pick(session.ask(Router::connections))
            say(Text.CONNECTION, target.name, target.ipv4)
            change(session, target, before)
        }
    }

    private fun change(session: Session, target: Connection, before: String): Outcome {
        var now = target
        var after: String? = null
        for (attempt in 1..limits.attempts) {
            say(Text.ATTEMPT, attempt, limits.attempts)
            now = redial(session, now)
            say(Text.CHECKING_IP)
            after = confirmedIp(limits.confirmSeconds)
            if (after != null && after != before) return Outcome(true, before, after, attempt, Text.RESULT_CHANGED)
            if (after == null) say(Text.IP_UNCONFIRMED) else say(Text.IP_SAME, after)
            if (attempt < limits.attempts) pace.sleep(limits.pauseSeconds)
        }
        val reason = when {
            after == null -> Text.RESULT_UNCONFIRMED
            now.kind == Kind.CGNAT && now.ipv4 != target.ipv4 -> Text.RESULT_CGNAT
            else -> Text.RESULT_SAME
        }
        return Outcome(false, before, after, limits.attempts, reason)
    }

    /** One reconnect. Returns the connection once it is back. */
    private fun redial(session: Session, connection: Connection): Connection {
        pace.stopIfCancelled()
        try {
            session.ask { it.pppReset(connection.id) }
        } catch (e: NoReply) {
            say(Text.NO_REPLY_CHECKING) // it may have worked, and a repeat could drop the new session
        }
        val dropped = wait(session, connection.id, limits.dropSeconds, 1) { !it.online || it.ipv4 != connection.ipv4 }
        say(if (dropped == null) Text.DROP_NOT_SEEN else Text.DROPPED)
        val back = wait(session, connection.id, limits.returnSeconds, 2) { it.online }
            ?: throw AppError(Text.DID_NOT_COME_BACK, limits.returnSeconds)
        say(Text.BACK_ONLINE, back.ipv4)
        return back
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

    /** Only ever on the user's own request. */
    fun reboot() {
        session { session ->
            pace.stopIfCancelled()
            try {
                session.ask(Router::reboot)
            } catch (e: NoReply) {
                // It often restarts before answering.
            }
        }
        say(Text.REBOOTING)
    }
}
