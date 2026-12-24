package weip

/** One admin session on a router. Everything outside the model's own file uses only this. */
interface Router {
    /** Identifies the device last contacted, so a different one is noticed later. */
    val fingerprint: String?

    /** Tries once. Throws `LoginRefused`, and never repeats a wrong password. */
    fun login(user: String, password: String)

    /** True once the session is over, also when there was none. */
    fun logout(): Boolean

    fun connections(): List<Connection>

    /** Has the router dial one connection again. Throws `NoReply` when the outcome is unknown. */
    fun pppReset(id: String)

    fun reboot()
}

/** `id` is saved with the login, so it must never change. */
class RouterModel(
    val id: String,
    val title: String,
    val defaultHost: String,
    val defaultUser: String,
    val open: (host: String, fingerprint: String?, net: Net, timeoutSeconds: Int) -> Router,
)

/** Every router the app knows. A new one is a file of its own and an entry here. */
val ROUTERS = listOf(HuaweiHG630.MODEL)
