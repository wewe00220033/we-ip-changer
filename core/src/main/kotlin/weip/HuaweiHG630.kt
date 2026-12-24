package weip

import java.io.IOException
import java.net.HttpRetryException
import java.net.URL
import java.util.Base64
import javax.net.ssl.HostnameVerifier
import javax.net.ssl.HttpsURLConnection
import org.json.JSONArray
import org.json.JSONObject

data class Csrf(val param: String, val token: String)

/** What the router's own login page sends. The password itself never leaves the phone. */
fun hashPassword(user: String, password: String, csrf: Csrf): String {
    val inner = Base64.getEncoder().encodeToString(sha256(password.toByteArray()).toByteArray())
    return sha256((user + inner + csrf.param + csrf.token).toByteArray())
}

/** One admin session on a Huawei HG630 V2 (firmware V100R001).
 *
 * The request shapes come from the router's own scripts: user_login.js, wan.js, menu.js and
 * device_mngt.js. They were tried on a real router with the Windows program first. */
class HuaweiHG630(
    private val host: String,
    fingerprint: String?,
    private val net: Net,
    private val timeoutSeconds: Int = 10,
) {
    private val tls = PinnedTls(fingerprint)
    private val cookies = mutableMapOf<String, String>()
    private var csrf = Csrf("", "")
    private var loggedIn = false

    /** Identifies the device last contacted, so a different one is noticed. */
    val fingerprint get() = tls.seen

    // --- transport ---------------------------------------------------------------------

    private fun open(path: String, body: Map<String, Any>? = null): String {
        var connection: HttpsURLConnection? = null
        try {
            connection = net.open(URL("https://$host$path")) as HttpsURLConnection
            connection.sslSocketFactory = tls.sockets
            // The certificate names no address; its fingerprint is checked instead.
            connection.hostnameVerifier = HostnameVerifier { _, _ -> true }
            connection.instanceFollowRedirects = false
            connection.useCaches = false
            connection.connectTimeout = timeoutSeconds * 1000
            connection.readTimeout = timeoutSeconds * 1000
            connection.setRequestProperty("Referer", "https://$host/")
            connection.setRequestProperty("Accept-Encoding", "identity")
            connection.setRequestProperty("Connection", "close")
            if (cookies.isNotEmpty()) {
                connection.setRequestProperty("Cookie", cookies.entries.joinToString("; ") { "${it.key}=${it.value}" })
            }
            if (body != null) send(connection, toJson(body).toByteArray())
            val status = try {
                connection.responseCode
            } catch (e: HttpRetryException) {
                e.responseCode()
            }
            if (status / 100 != 2) fail(status, path)
            remember(connection)
            return connection.inputStream.use { it.readBytes() }.toString(Charsets.UTF_8)
        } catch (e: IOException) {
            if (tls.mismatch) throw AppError(Text.CERTIFICATE_CHANGED)
            throw NoReply(host, e.message ?: e.javaClass.simpleName)
        } finally {
            connection?.disconnect()
        }
    }

    private fun send(connection: HttpsURLConnection, data: ByteArray) {
        connection.requestMethod = "POST"
        connection.doOutput = true
        connection.setRequestProperty("Content-Type", "application/json;charset=UTF-8")
        connection.setRequestProperty("X-Requested-With", "XMLHttpRequest")
        // Without this, Java may silently send a command again when the connection breaks.
        connection.setFixedLengthStreamingMode(data.size)
        connection.outputStream.use { it.write(data) }
    }

    private fun fail(status: Int, path: String): Nothing {
        // Without a valid login this firmware answers 404 to every API call.
        if (loggedIn && status in listOf(401, 403, 404) && path.startsWith("/api/")) throw SessionExpired()
        throw AppError(Text.ROUTER_HTTP_ERROR, status, path)
    }

    private fun remember(connection: HttpsURLConnection) {
        for ((name, values) in connection.headerFields) {
            if (!name.equals("Set-Cookie", ignoreCase = true)) continue
            for (value in values) {
                val pair = value.substringBefore(";")
                cookies[pair.substringBefore("=").trim()] = pair.substringAfter("=", "").trim()
            }
        }
    }

    private fun loadCsrf(page: String) {
        val html = open(page)
        fun find(name: String) = Regex("""<meta\s+name="$name"\s+content="([^"]+)"""").find(html)?.groupValues?.get(1)
        csrf = Csrf(
            find("csrf_param") ?: throw AppError(Text.ROUTER_UNSUPPORTED, TITLE),
            find("csrf_token") ?: throw AppError(Text.ROUTER_UNSUPPORTED, TITLE),
        )
    }

    /** POST once with the current token and remember the next one. */
    private fun exchange(path: String, fields: Map<String, Any>): JSONObject {
        val token = mapOf("csrf_param" to csrf.param, "csrf_token" to csrf.token)
        val reply = unwrapJson(open(path, mapOf("csrf" to token) + fields)) as? JSONObject
            ?: throw AppError(Text.REPLY_UNREADABLE)
        val next = Csrf(reply.text("csrf_param"), reply.text("csrf_token"))
        if (next.param.isNotEmpty() && next.token.isNotEmpty()) csrf = next
        return reply
    }

    /** A rejected token means nothing was done, so only that case is sent again. */
    private fun command(path: String, fields: Map<String, Any> = emptyMap()) {
        var reply = exchange(path, fields)
        if (reply.optInt("errcode") == CSRF_REJECTED) {
            loadCsrf(ADMIN_PAGE)
            reply = exchange(path, fields)
        }
        val code = reply.optInt("errcode")
        if (code == DENIED) throw AppError(Text.ROUTER_DENIED)
        if (code != 0) throw AppError(Text.ROUTER_REFUSED, code)
    }

    // --- session -----------------------------------------------------------------------

    /** Never tries a wrong password again: the router locks after three. */
    fun login(user: String, password: String) {
        loggedIn = false
        loadCsrf("/")
        fun attempt() = exchange(
            "/api/system/user_login",
            mapOf("data" to mapOf("UserName" to user, "Password" to hashPassword(user, password, csrf))),
        )
        var reply = attempt()
        // A rejected token: the password was not looked at yet.
        if (reply.optInt("errcode") == CSRF_REJECTED) reply = attempt()
        val answer = reply.text("errorCategory")
        if (answer != "ok") {
            throw LoginRefused(LOGIN_ERRORS[answer] ?: Text.LOGIN_UNEXPECTED, answer == WRONG_PASSWORD, answer)
        }
        loggedIn = true
        try {
            loadCsrf(ADMIN_PAGE) // the browser does this next; it renews the token
        } catch (e: AppError) {
            // The token from the login reply still works, or the next call will tell.
        }
    }

    /** True once the session is over. */
    fun logout(): Boolean {
        if (!loggedIn) return true
        try {
            command("/api/system/user_logout")
        } catch (e: SessionExpired) {
            // It is over already.
        } catch (e: AppError) {
            return false
        }
        loggedIn = false
        return true
    }

    // --- actions -----------------------------------------------------------------------

    fun connections(): List<Connection> {
        val reply = unwrapJson(open(WAN_API))
        val items = if (reply is JSONArray) (0 until reply.length()).map { reply.opt(it) } else listOf(reply)
        return items.filterIsInstance<JSONObject>().filter { it.text("ID").isNotEmpty() }.map(::read)
            .ifEmpty { throw AppError(Text.WAN_EMPTY) }
    }

    private fun read(item: JSONObject) = Connection(
        id = item.text("ID"),
        name = item.text("Name").ifEmpty { item.text("Alias") }.ifEmpty { item.text("ID") },
        isPpp = item.text("ConnectionType").startsWith("PPP"),
        carriesInternet = "INTERNET" in item.text("ServiceList").uppercase(),
        status = item.text("ConnectionStatus").ifEmpty { "-" },
        connected = item.text("ConnectionStatus") == "Connected",
        ipv4 = cleanIpv4(item.text("IPv4Addr")),
        linkUp = item.text("AccessStatus") != "Down",
        default = item.text("IsDefault") in listOf("1", "true"),
    )

    /** The PPP reset button: the router drops the connection and dials again immediately. */
    fun pppReset(id: String) = command(WAN_API, mapOf("action" to "pppreset", "data" to mapOf("ID" to id)))

    fun reboot() {
        loadCsrf(ADMIN_PAGE)
        try {
            command("/api/service/reboot.cgi")
        } finally {
            loggedIn = false // it is going down; there is nothing left to log out of
        }
    }

    companion object {
        const val TITLE = "Huawei HG630 V2"
        const val DEFAULT_HOST = "192.168.1.1"
        const val DEFAULT_USER = "admin"
        private const val ADMIN_PAGE = "/html/advance.html"
        private const val WAN_API = "/api/ntwk/wan"
        private const val CSRF_REJECTED = 1 // values of "errcode"
        private const val DENIED = 9004
        private const val WRONG_PASSWORD = "user_pass_err"
        private val LOGIN_ERRORS = mapOf(
            WRONG_PASSWORD to Text.LOGIN_WRONG,
            "Three_time_err" to Text.LOGIN_LOCKED,
            "Three_time_err_multi" to Text.LOGIN_LOCKED,
            "Duplicate_login" to Text.LOGIN_DUPLICATE,
            "Too_Many_user" to Text.LOGIN_CROWDED,
        )
    }
}
