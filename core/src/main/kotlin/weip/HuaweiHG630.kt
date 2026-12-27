package weip

import java.io.IOException
import java.net.HttpRetryException
import java.net.URL
import java.time.DateTimeException
import java.time.LocalDateTime
import java.util.Base64
import java.util.Locale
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
 * The request shapes come from the router's own scripts: user_login.js, wan.js, menu.js,
 * device_mngt.js, parent_control.js and wlan_access_view.js. They were tried on a real router with
 * the Windows program first. Those from wlan_guest.js and lan_server.js were only read there. */
class HuaweiHG630(
    private val host: String,
    fingerprint: String?,
    private val net: Net,
    private val timeoutSeconds: Int,
) : Router {
    private val tls = PinnedTls(fingerprint)
    private val cookies = mutableMapOf<String, String>()
    private var csrf = Csrf("", "")
    private var loggedIn = false

    override val fingerprint get() = tls.seen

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
    private fun command(path: String, fields: Map<String, Any> = emptyMap(), denied: Text = Text.ROUTER_DENIED) {
        var reply = exchange(path, fields)
        if (reply.optInt("errcode") == CSRF_REJECTED) {
            loadCsrf(ADMIN_PAGE)
            reply = exchange(path, fields)
        }
        val code = reply.optInt("errcode")
        if (code == DENIED) throw AppError(denied)
        if (code != 0) throw AppError(Text.ROUTER_REFUSED, code)
    }

    override fun probe() = loadCsrf("/")

    // --- session -----------------------------------------------------------------------

    /** Never tries a wrong password again: the router locks after three. */
    override fun login(user: String, password: String) {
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
    override fun logout(): Boolean {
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

    private fun list(path: String) = unwrapJson(open(path)).let { if (it is JSONArray) it.objects() else listOf(it as JSONObject) }

    override fun connections() = list(WAN_API).filter { it.text("ID").isNotEmpty() }.map(::read)
        .ifEmpty { throw AppError(Text.WAN_EMPTY) }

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
    override fun pppReset(id: String) = command(WAN_API, mapOf("action" to "pppreset", "data" to mapOf("ID" to id)))

    /** The Connect button of the router's own page. */
    override fun connect(id: String) = command(WAN_API, mapOf("action" to "trigger", "data" to mapOf("Path" to id, "Trigger" to CONNECT)))

    override fun reboot() {
        loadCsrf(ADMIN_PAGE)
        try {
            command("/api/service/reboot.cgi")
        } finally {
            loggedIn = false // it is going down; there is nothing left to log out of
        }
    }

    // --- the devices at home -----------------------------------------------------------

    override fun devices() = list(DEVICES_API).filter { macKey(it.text("MACAddress")).isNotEmpty() }.map {
        Device(
            mac = it.text("MACAddress"),
            // A name from these programs is for the book. The rest shows what the router knows.
            name = it.text("ActualName").trim().takeIf { own -> own.isNotEmpty() && Labels.read(own) == null } ?: it.text("HostName").trim(),
            ip = cleanIpv4(it.text("IPAddress")),
            active = yes(it.text("Active46").ifEmpty { it.text("Active") }),
            source = it.text("AddressSource"),
            port = it.text("Layer2Interface"),
            host = it.text("HostName").trim(),
            signal = it.text("Rssi").toIntOrNull()?.takeIf { dbm -> dbm < 0 },
            label = it.text("ActualName").trim(),
            ruled = it.text("MacFilterID").isNotEmpty() || yes(it.text("ParentControlEnable")),
            raw = it.plain(),
        )
    }

    /** What the page of a device sends: all that the router said about it. */
    override fun saveLabel(device: Device, label: String) =
        command(DEVICES_API, mapOf("action" to "update", "data" to device.raw + ("ActualName" to label)))

    /** The router sends to the devices what they download. */
    override fun traffic(): Map<String, Moved> {
        fun moved(item: JSONObject): Moved {
            val (down, up, packetsDown, packetsUp) = listOf("sendbytes", "receivebytes", "sendpacket", "receivepacket")
                .map { item.text(it).toLongOrNull() ?: throw AppError(Text.REPLY_UNREADABLE) }
            return Moved(down, up, packetsDown, packetsUp)
        }
        val ports = list(PORTS_API).associate { it.text("ID").uppercase(Locale.ROOT) to moved(it) }
        val air = list(AIR_API).map(::moved).reduceOrNull(Moved::plus) ?: return ports
        return ports + (AIR to air)
    }

    /** Null for a log that is set to leave such lines out, because then nothing follows from it. */
    override fun log(): List<LogLine>? {
        val reply = list(LOG_API).firstOrNull()?.takeIf { it.has("LogContent") } ?: throw AppError(Text.REPLY_UNREADABLE)
        if (reply.text("DisplayType") != "0" || reply.text("DisplayLevel") !in ALL_LINES) return null
        return reply.text("LogContent").lines().mapNotNull { line ->
            val (time, words) = LOG_LINE.matchEntire(line.trim())?.destructured ?: return@mapNotNull null
            val at = try {
                LocalDateTime.parse(time.replace(' ', 'T'))
            } catch (e: DateTimeException) {
                return@mapNotNull null
            }
            val (mac, how) = JOINED.matchEntire(words)?.destructured ?: return@mapNotNull LogLine(at)
            LogLine(at, macKey(mac), how.equals("connected", ignoreCase = true))
        }.asReversed().toList()
    }

    override fun clock(): Clock {
        val reply = list(CLOCK_API).first()
        try {
            return Clock(LocalDateTime.parse(reply.text("CurrentLocalTime").take(19)), reply.text("Status"))
        } catch (e: DateTimeException) {
            throw AppError(Text.REPLY_UNREADABLE)
        }
    }

    override fun rules() = list(RULES_API).filter { it.text("ID").isNotEmpty() }.map { item ->
        val macs = item.optJSONArray("Devices")?.objects().orEmpty().map { it.text("MACAddress") }
        val rule = Rule(item.text("ID"), item.text("RuleName"), macs, emptyList(), yes(item.text("Enable")))
        // The times matter only for rules that this app made.
        if (rule.use == null) rule else rule.copy(week = week(item))
    }

    private fun week(item: JSONObject): List<IntRange?> {
        fun times(day: String) = minute(item.text(day + "From"))..minute(item.text(day + "To"))
        if (item.text("TimeMode") == DAILY) return List(7) { times("Daily") }
        return DAYS.map { if (yes(item.text(it + "enable"))) times(it) else null }
    }

    /** Everything that the router's page sends, also the parts that this kind does not use. */
    override fun saveRule(rule: Rule) {
        val data = mutableMapOf<String, Any>(
            "ID" to rule.id, "RuleName" to rule.name, "Enable" to if (rule.enabled) 1 else 0, "TimeMode" to WEEKLY,
            "DailyFrom" to "08:00", "DailyTo" to "23:00", "Devices" to rule.macs.map { mapOf("MACAddress" to it) },
        )
        for ((day, allowed) in DAYS.zip(rule.week)) {
            val times = allowed ?: ALL_DAY
            data += mapOf(day + "From" to time(times.first), day + "To" to time(times.last), day + "enable" to (allowed != null))
        }
        val action = if (rule.id.isEmpty()) "create" else "update"
        command(RULES_API, mapOf("action" to action, "data" to data), denied = Text.RULES_FULL)
    }

    override fun removeRule(id: String) = command(RULES_API, mapOf("action" to "delete", "data" to mapOf("ID" to id)))

    override fun wifiLists() = list(WIFI_LISTS_API).map { item ->
        val macs = item.optJSONArray("MACAddresses")?.objects()?.map { it.text("MACAddress") }
        val policy = item.text("MacFilterPolicy").toIntOrNull()
        // Writing back a list that was not fully understood would lose somebody.
        if (item.text("ID").isEmpty() || macs == null || policy == null || macs.any { macKey(it).isEmpty() }) {
            throw AppError(Text.REPLY_UNREADABLE)
        }
        WifiList(item.text("ID"), item.text("FrequencyBand"), yes(item.text("MACAddressControlEnabled")), policy, macs)
    }

    override fun saveWifiList(changed: WifiList) = command(
        WIFI_LISTS_API,
        mapOf(
            "data" to mapOf(
                "ID" to changed.id, "FrequencyBand" to changed.band, "MACAddressControlEnabled" to changed.enabled,
                "MacFilterPolicy" to changed.policy, "MacFilters" to changed.macs.map { mapOf("MACAddress" to it) },
            ),
        ),
    )

    override fun guestWifi(): GuestWifi? {
        val all = list("$GUEST_WIFI_API?showpass=true").map { it.plain() }
        if (all.any { it["ID"].toString().isEmpty() || it["Enable"] !is Boolean || it["SecMode"] !is String }) throw AppError(Text.REPLY_UNREADABLE)
        return all.firstOrNull { it["Frequency"] != "5GHz" }?.let(::GuestWifi)
    }

    /** What the router's page sends: every plain value, and of the four WEP keys the one in use. */
    override fun saveGuestWifi(changed: GuestWifi) {
        val data = changed.raw.filterValues { it !is Map<*, *> && it !is List<*> }.toMutableMap()
        if (data["SecMode"] == "Basic") data["WepKey"] = (changed.raw["WepKeys"] as? Map<*, *>)?.get(data["WepKeyIndex"].toString()) ?: ""
        command(GUEST_WIFI_API, mapOf("data" to data))
    }

    override fun homeDns(): HomeDns {
        val raw = list(LAN_API).first().plain()
        val needed = listOf("ID", "dnsmode", "DNSServerone", "DNSServertwo", "ServerEnable", "MinIP", "MaxIP")
        if (!raw.keys.containsAll(needed)) throw AppError(Text.REPLY_UNREADABLE)
        return HomeDns(raw)
    }

    override fun saveHomeDns(changed: HomeDns) = command(LAN_API, mapOf("data" to changed.raw))

    companion object {
        private const val TITLE = "Huawei HG630 V2"
        val MODEL = RouterModel("huawei_hg630", TITLE, "192.168.1.1", "admin", ::HuaweiHG630)
        private const val ADMIN_PAGE = "/html/advance.html"
        private const val WAN_API = "/api/ntwk/wan"
        private const val DEVICES_API = "/api/system/HostInfo"
        private const val RULES_API = "/api/ntwk/macfilter" // "Time Rules" on the parental control page
        private const val CLOCK_API = "/api/ntwk/sntp"
        private const val WIFI_LISTS_API = "/api/ntwk/wlanfilterone" // "WLAN Access", one entry for each network
        private const val GUEST_WIFI_API = "/api/ntwk/wlan_ssids" // every network but the main one
        private const val LAN_API = "/api/ntwk/lan_server" // what devices are told when they join
        private const val PORTS_API = "/api/ntwk/lan_info" // the page "Statistics"
        private const val AIR_API = "/api/ntwk/wifi_info"
        private const val LOG_API = "/api/system/loginfo" // its last 200 lines, which a restart does not delete

        // "2026-03-02 20:00:00|User Level|Notice|phone 00:00:5E:00:53:01 is connected."
        private val LOG_LINE = Regex("""(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\|[^|]*\|[^|]*\|(.*)""")
        private val JOINED = Regex("""(?:.*\s)?([0-9A-F]{2}(?::[0-9A-F]{2}){5}) is (connected|disconnected)\.?\s*""", RegexOption.IGNORE_CASE)
        private val ALL_LINES = listOf("Debug", "Informational", "Notice") // levels of a log that has these lines
        private const val DAILY = "0" // values of "TimeMode"
        private const val WEEKLY = "1"
        private val DAYS = listOf("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
        private const val CONNECT = 2 // a value of "Trigger" in wan.js; 1 disconnects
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

private fun yes(value: String) = value == "1" || value.equals("true", ignoreCase = true)

private fun minute(time: String): Int {
    val parts = time.split(":").map { it.toIntOrNull() ?: throw AppError(Text.REPLY_UNREADABLE) }
    if (parts.size < 2) throw AppError(Text.REPLY_UNREADABLE)
    return parts[0] * 60 + parts[1]
}

private fun time(minute: Int) = "${two(minute / 60)}:${two(minute % 60)}"

private fun two(number: Int) = number.toString().padStart(2, '0')
