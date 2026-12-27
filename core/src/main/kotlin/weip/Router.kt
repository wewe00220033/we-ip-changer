package weip

/** One admin session on a router. Everything outside the model's own file uses only this. */
interface Router {
    /** Identifies the device last contacted, so a different one is noticed later. */
    val fingerprint: String?

    /** Checks that this router answers as expected, without logging in. */
    fun probe()

    /** Tries once. Throws `LoginRefused`, and never repeats a wrong password. */
    fun login(user: String, password: String)

    /** True once the session is over, also when there was none. */
    fun logout(): Boolean

    fun connections(): List<Connection>

    /** Has the router dial one connection again. Throws `NoReply` when the outcome is unknown. */
    fun pppReset(id: String)

    /** Has the router dial a connection that stayed down. */
    fun connect(id: String)

    fun reboot()

    // --- the devices at home -----------------------------------------------------------

    fun devices(): List<Device>

    /** Writes this in `Device.label` and leaves everything else about the device as it is. */
    fun saveLabel(device: Device, label: String)

    fun clock(): Clock

    /** The time rules, also those that the user made on the router's own page. */
    fun rules(): List<Rule>

    /** Replaces the rule with this id, or makes a new one when the id is empty. */
    fun saveRule(rule: Rule)

    fun removeRule(id: String)

    /** What each way into the home has carried so far. Empty for a model that does not count. */
    fun traffic(): Map<String, Moved>

    /** Who joined and left the router's own Wi-Fi, the oldest first. Null where that is not known. */
    fun log(): List<LogLine>? = null

    fun wifiLists(): List<WifiList>

    /** Replaces the whole list and its mode at once, so a wrong one locks everybody out. */
    fun saveWifiList(changed: WifiList)

    /** Null on a router without one. */
    fun guestWifi(): GuestWifi?

    fun saveGuestWifi(changed: GuestWifi)

    fun homeDns(): HomeDns

    fun saveHomeDns(changed: HomeDns)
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
