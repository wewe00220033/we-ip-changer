package weip

/** A logged-in router. */
class Session internal constructor(
    private val router: Router,
    private val login: Login,
    private val logins: Logins,
    private val say: (Message) -> Unit,
) {
    private var renewals = 2

    /** What goes through the network, once it was counted in this session. */
    internal var usage: Usage? = null

    /** Who was here when, once the router's log was read. */
    internal var presence: Presence? = null

    /** Tells two routers apart. */
    internal val id get() = router.fingerprint ?: login.host

    internal fun signIn() = try {
        router.login(login.user, login.password)
    } catch (e: LoginRefused) {
        if (!e.wrongPassword) throw e
        logins.forget() // trying it again next time would soon lock the router
        throw AppError(Text.SAVED_WRONG)
    }

    internal fun close() {
        if (!router.logout() && !router.logout()) say(Message(Text.LOGOUT_UNCONFIRMED))
    }

    /** For what is not worth another login. */
    internal fun <T> askOnce(action: (Router) -> T) = action(router)

    /** If the login had ended, log in and run the action again. */
    fun <T> ask(action: (Router) -> T): T {
        while (true) {
            try {
                return action(router)
            } catch (e: SessionExpired) {
                if (renewals-- <= 0) throw e
                say(Message(Text.SESSION_RENEWED))
                signIn()
            }
        }
    }

    /** For a change whose outcome is looked up afterwards anyway. */
    fun send(action: (Router) -> Unit) {
        try {
            ask(action)
        } catch (e: NoReply) {
            say(Message(Text.NO_REPLY_CHECKING))
        }
    }
}

/** Opens sessions with the saved login. */
class Sessions(
    private val logins: Logins,
    private val net: Net,
    private val limits: Limits = Limits(),
    private val routers: List<RouterModel> = ROUTERS,
    private val say: (Message) -> Unit = {},
) {
    /** Always logs out at the end, whatever happens. */
    fun <T> open(work: (Session) -> T): T {
        val login = logins.load() ?: throw AppError(Text.NOT_LINKED)
        val model = routers.firstOrNull { it.id == login.model } ?: throw AppError(Text.SAVED_UNREADABLE)
        val session = Session(model.open(login.host, login.fingerprint, net, limits.requestSeconds), login, logins, say)
        try {
            session.signIn()
            return work(session)
        } finally {
            session.close()
        }
    }
}
