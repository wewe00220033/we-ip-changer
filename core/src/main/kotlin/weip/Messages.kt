package weip

/** Everything the program can say. The words are in the app's strings.xml files. */
enum class Text {
    CANCELLED, UNEXPECTED, NO_WIFI,
    PASSWORD_EMPTY, HOST_NOT_LOCAL, NOT_LINKED, SETUP_DONE, SAVE_FAILED, SAVED_UNREADABLE, SAVED_WRONG,
    LOGIN_WRONG, LOGIN_LOCKED, LOGIN_DUPLICATE, LOGIN_CROWDED, LOGIN_UNEXPECTED,
    SESSION_EXPIRED, SESSION_RENEWED, LOGOUT_UNCONFIRMED,
    ROUTER_UNREACHABLE, ROUTER_HTTP_ERROR, ROUTER_UNSUPPORTED, ROUTER_DENIED, ROUTER_REFUSED,
    REPLY_UNREADABLE, CERTIFICATE_CHANGED, REBOOTING,
    WAN_EMPTY, WAN_NONE, WAN_SEVERAL, ACTIVE_CONNECTION, CONNECTION, CONNECTIONS_HIDDEN,
    KIND_PUBLIC, KIND_CGNAT, KIND_PRIVATE,
    CHECKING_IP, IP_NOW, IP_SAME, IP_UNCONFIRMED, IP_UNKNOWN_BEFORE, WARP_ON,
    ATTEMPT, NO_REPLY_CHECKING, DROPPED, DROP_NOT_SEEN, BACK_ONLINE, DID_NOT_COME_BACK,
    UPDATE_CHECKING, UPDATE_NONE, UPDATE_DOWNLOADING, UPDATE_CONFIRM,
    UPDATE_UNREACHABLE, UPDATE_DAMAGED, UPDATE_REFUSED, UPDATE_FAILED,
    RESULT_CHANGED, RESULT_SAME, RESULT_CGNAT, RESULT_UNCONFIRMED,
    BOOK_DAMAGED, DEVICES_COUNT, DEVICE_GONE, DEVICE_GUARDED, DEVICE_OTHER_RULE, OWN_DEVICE_UNKNOWN, NOBODY_TO_CUT,
    MAC_WRONG, IP_UNKNOWN, NAME_MISSING, GUEST_GUARDED, FORGET_NOT_NOW, ROUTER_CLOCK_WRONG, RULES_FULL, CUT_LENGTH, CUT_UNCONFIRMED, RESTORE_UNCONFIRMED,
    WIFI_OPEN, WIFI_GUARDED, WIFI_FULL, WIFI_LAST, WIFI_UNCONFIRMED, WIFI_NO_LIST, WIFI_LOCKOUT,
    DONE_CUT, DONE_RESTORED, DONE_GUEST, DONE_WIFI_ON, DONE_WIFI_OFF, DONE_WIFI_OPEN, DONE_WIFI_ONLY, DONE_CUT_OTHERS, DONE_CUT_ALL, DONE_RESTORED_HOME, DONE_RESTORED_ALL,
}

class Message(val text: Text, vararg args: Any) {
    val args: List<String> = args.map { it.toString() }

    override fun toString() = "$text$args"
}

/** An expected failure that a person can act on. */
open class AppError(val problem: Message) : Exception(problem.toString()) {
    constructor(text: Text, vararg args: Any) : this(Message(text, *args))
}

/** The router ignored the request because our login ended, so repeating it is safe. */
class SessionExpired : AppError(Text.SESSION_EXPIRED)

/** The connection broke, so we don't know whether the router got the request. */
class NoReply(host: String, reason: String) : AppError(Text.ROUTER_UNREACHABLE, host, reason)

class LoginRefused(text: Text, val wrongPassword: Boolean, answer: String) : AppError(text, answer)

class Cancelled : AppError(Text.CANCELLED)
