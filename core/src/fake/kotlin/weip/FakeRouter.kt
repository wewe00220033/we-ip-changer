package weip

import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.net.InetAddress
import java.net.Socket
import java.security.KeyStore
import java.security.Security
import java.time.DayOfWeek
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.temporal.ChronoUnit
import java.util.Base64
import java.util.Locale
import java.util.UUID
import javax.net.ssl.KeyManagerFactory
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLServerSocket
import kotlin.concurrent.thread
import org.json.JSONObject

/** An HTTPS server that behaves like the pages of the HG630 V2 that the app uses.
 *
 * The rules (hash, single-use tokens, 404 without a session, one admin, lock after three wrong
 * passwords, `while(1);` guard, plain-RSA encryption only) follow the router's own behaviour. */
class FakeRouter : AutoCloseable {
    class Call(val method: String, val path: String, val action: String?)

    private class Reply(val body: String, val status: Int = 200, val cookie: String? = null)

    @Volatile var ip = "5.6.7.8"
    @Volatile var session: String? = null
    @Volatile var failures = 0
    @Volatile var otherAdmin = false
    @Volatile var pollsWhenDown = 2
    @Volatile var rejectTokens = 0
    @Volatile var expireAfterReset = false
    @Volatile var dropResetReply = false
    @Volatile var connectWorks = false // whether the Connect command ends a line that stays down
    @Volatile var restarts = 6 // how many visitors get no answer after a restart
    @Volatile private var asleep = 0
    @Volatile var foreign = false // some other device, without the router's pages
    val nextIps = ArrayDeque<String>() // the address after each reset; empty keeps the same one
    val extraWans = mutableListOf<Map<String, Any>>()
    val calls: MutableList<Call> = java.util.Collections.synchronizedList(mutableListOf())

    val problems: MutableList<String> = java.util.Collections.synchronizedList(mutableListOf())

    /** The fields of a real HG630 V2 that matter here. The addresses are reserved for examples. */
    class Host(val mac: String, val name: String, val ip: String, @Volatile var active: Boolean = true, @Volatile var port: String = "SSID1", val signal: Int? = null) {
        @Volatile var label = "" // its name on the router's own page
        @Volatile var ruled = false
    }

    @Volatile var namesFault = "" // what goes wrong when the name of a device is saved
    val hosts = mutableListOf(
        Host(PHONE, "my-phone", PHONE_IP), Host(TV, "tv", "192.168.1.9"), Host(PC, "desktop", "192.168.1.7", port = "LAN1"),
        Host(KID, "Kid-Phone-Wireless", "192.168.1.10", active = false), Host(KID_CABLE, "Kid-Phone-Ethernet", "192.168.1.31", port = "LAN4"),
    )
    /** What each way has carried: bytes to the devices and from them, and the packets of both. */
    val traffic = listOf("LAN1", "LAN2", "LAN3", "LAN4", "WIFI").associateWith { LongArray(4) }
    @Volatile var counts = true // does it have the page with the counters?

    /** Lines of its own log, the newest first. */
    val journal: MutableList<String> = java.util.Collections.synchronizedList(mutableListOf())
    @Volatile var journalLevel: String? = "Debug" // null: there is no such page

    /** One more line in its log about somebody who joined its Wi-Fi, or left. */
    fun join(mac: String, on: Boolean = true, at: LocalDateTime = clock()) {
        val time = at.truncatedTo(ChronoUnit.SECONDS).plusNanos(1).toString().take(19).replace('T', ' ')
        journal.add(0, "$time|User Level|Notice| $mac is ${if (on) "connected" else "disconnected"}.")
    }

    /** Real counters begin again after 32 bits. */
    fun move(way: String, down: Long = 0, up: Long = 0) = synchronized(this) {
        listOf(down, up, down / 1000, up / 1000).forEachIndexed { n, more -> traffic.getValue(way).let { it[n] = (it[n] + more) % (1L shl 32) } }
    }

    private fun counters(way: String) = listOf("sendbytes", "receivebytes", "sendpacket", "receivepacket").zip(traffic.getValue(way).toList()).toMap()

    val rules: MutableList<Map<String, Any>> = java.util.Collections.synchronizedList(mutableListOf())
    @Volatile var maxRules = 8
    @Volatile var clock: () -> LocalDateTime = { LocalDateTime.now() }
    @Volatile var clockStatus = "Synchronized"
    val lostReplies = mutableListOf<String>() // actions on rules that are carried out without an answer
    val ignored = mutableListOf<String>() // actions on rules that are accepted without any effect
    @Volatile var allowed: List<String>? = null // the Wi-Fi's allow list; null while everybody may join
    @Volatile var resting = emptyList<String>() // who is still on that list while everybody may join
    @Volatile var wifiForgets = false // a list that is not in use loses its devices
    @Volatile var wifiPolicy = 1 // 0 keeps those on the list out instead
    @Volatile var wifiFault = "" // what goes wrong when it is saved: "ignored", "loses", "opens" or "no answer"
    private var nextRule = 1

    /** The guest network as the router lists it, or null when it has none. */
    @Volatile var guest: Map<String, Any>? = mapOf(
        "ID" to WIFI_ID.replace("1.", "2."), "Name" to "SSID2", "Ssid" to "SPARE", "Enable" to false, "SecMode" to "11i",
        "WpaPreSharedKey" to "guest-key-1", "WpaEncModes" to "TKIPEncryption", "BasicAuthMode" to "None", "WepKeyIndex" to 1,
        "WepKeys" to (1..4).associate { "$it" to "wep-key-$it-123" }, "IsolateControl" to false, "HideBroadcast" to false,
        "X_AssociateDeviceNum" to 32, "Frequency" to "2.4GHz",
    )

    /** What it tells devices when they join. */
    @Volatile var lan: Map<String, Any> = mapOf(
        "ID" to "InternetGatewayDevice.LANDevice.1.LANHostConfigManagement.", "ServerEnable" to true, "MinIP" to "192.168.1.2",
        "MaxIP" to "192.168.1.254", "DHCPLeaseTime" to 60, "dnsmode" to "false", "DNSServerone" to "192.168.1.1",
        "DNSServertwo" to "192.168.1.1", "PassthroughMACAddress" to "", "AssociatedConnection" to JSONObject.NULL,
    )
    @Volatile var fault = "" // what goes wrong when one of these two is saved: "ignored", "opens", "breaks" or "no answer"

    /** The page sends every plain value, and one WEP key only while WEP is in use. */
    private fun changeGuest(data: Map<String, Any>): Int {
        val old = guest ?: return 9003
        val plain = old.filterValues { it !is Map<*, *> }.keys + if (old["SecMode"] == "Basic") setOf("WepKey") else emptySet()
        if (data.keys != plain) return 9003
        if (fault != "ignored") guest = old + (data - "WepKey") + if (fault == "opens") mapOf("SecMode" to "None") else emptyMap()
        return 0
    }

    private fun changeLan(data: Map<String, Any>): Int {
        if (data.keys != lan.keys || data["dnsmode"] !in listOf("true", "false")) return 9003
        if (fault != "ignored") lan = lan + data + if (fault == "breaks") mapOf("MaxIP" to "192.168.1.2") else emptyMap()
        return 0
    }

    /** Does the internet work for this device then? What the rules are for. */
    fun allows(mac: String, moment: LocalDateTime): Boolean = synchronized(this) {
        val time = "%02d:%02d".format(Locale.ROOT, moment.hour, moment.minute)
        val day = nameOf(moment.dayOfWeek)
        rules.filter { it["Enable"] == 1 && mac in macsOf(it) }.all {
            val from = if (it["TimeMode"] == "0") "Daily" else day
            (from == "Daily" || it[day + "enable"] == true) &&
                time >= it[from + "From"].toString() && time < it[from + "To"].toString()
        }
    }

    fun offline(moment: LocalDateTime = clock()) = hosts.map { it.mac }.filterNot { allows(it, moment) }.toSet()

    fun macsOf(rule: Map<String, Any>) = (rule["Devices"] as List<*>).map { (it as Map<*, *>)["MACAddress"].toString() }

    private fun nameOf(day: DayOfWeek) = day.name.lowercase(Locale.ROOT).replaceFirstChar { it.uppercase(Locale.ROOT) }

    /** The error number. */
    private fun changeRule(action: String, data: JSONObject): Int {
        val known = rules.firstOrNull { it["ID"] == data.text("ID") }
        if (action == "delete") return if (known != null && rules.remove(known)) 0 else 9003
        val rule = plain(data)
        val times = (listOf("Daily") + DayOfWeek.values().map(::nameOf)).map { data.text(it + "From") to data.text(it + "To") }
        val good = times.all { (from, to) -> from.length == 5 && to.length == 5 && from < to }
        if (!good || macsOf(rule).isEmpty() || data.text("RuleName").length !in 1..64) return 9003
        if (rules.any { it["RuleName"] == data.text("RuleName") && it !== known }) return 9003
        if (action == "update") {
            if (known == null) return 9003
            rules[rules.indexOf(known)] = rule
            return 0
        }
        if (rules.size >= maxRules) return 9004
        rules += rule + ("ID" to "InternetGatewayDevice.X_TimeRule.${nextRule++}.")
        return 0
    }

    /** A rule made on the router's own page. */
    fun ownRule(mac: String) {
        rules += mapOf(
            "ID" to "InternetGatewayDevice.X_TimeRule.${nextRule++}.", "RuleName" to "homework", "Enable" to 1, "TimeMode" to "0",
            "DailyFrom" to "08:00", "DailyTo" to "23:00", "Devices" to listOf(mapOf("MACAddress" to mac)),
        )
    }

    private fun plain(data: JSONObject): Map<String, Any> = data.keys().asSequence().associateWith { key ->
        val value = data.get(key)
        if (value is org.json.JSONArray) (0 until value.length()).map { plain(value.getJSONObject(it)) } else value
    }

    /** The whole list and its mode are replaced by what was sent, as on the router. */
    private fun changeWifi(data: JSONObject): Int {
        val macs = data.getJSONArray("MacFilters").let { list -> (0 until list.length()).map { list.getJSONObject(it).text("MACAddress") } }
        if (data.text("ID") != WIFI_ID || data.text("FrequencyBand") != "2.4GHz" || macs.size > 32) return 9003
        val fault = wifiFault
        if (fault != "no answer") wifiFault = ""
        if (fault == "ignored") return 0
        val on = data.getBoolean("MACAddressControlEnabled") && data.getInt("MacFilterPolicy") == 1 && fault != "opens"
        val kept = if (fault == "loses") macs.take(1) else macs
        allowed = if (on) kept else null
        resting = if (on || wifiForgets) emptyList() else kept
        return 0
    }

    private var downPolls = 0
    private var csrf = Csrf("p0", "t0")
    private val server = secureServer()
    val host = "127.0.0.1:${server.localPort}"

    init {
        thread(isDaemon = true) {
            while (!server.isClosed) {
                val socket = try {
                    server.accept()
                } catch (e: Exception) {
                    break
                }
                thread(isDaemon = true) {
                    try {
                        socket.use(::serve)
                    } catch (e: Exception) {
                        problems += e.toString() // for example, the other side refused the certificate
                    }
                }
            }
        }
    }

    override fun close() = server.close()

    fun count(path: String, action: String? = null) =
        calls.toList().count { it.method == "POST" && it.path == path && it.action == action }

    val resets get() = count(WAN, "pppreset")

    private fun serve(socket: Socket) {
        synchronized(this) { if (asleep-- > 0) return }
        val input = socket.getInputStream()
        val (method, path) = line(input).split(" ")
        val headers = generateSequence { line(input).ifEmpty { null } }
            .associate { it.substringBefore(":").lowercase() to it.substringAfter(":").trim() }
        val body = ByteArray(headers["content-length"]?.toInt() ?: 0)
        var size = 0
        while (size < body.size) size += input.read(body, size, body.size - size).also { check(it > 0) }
        val authed = session != null && "SessionID=$session" in headers["cookie"].orEmpty()
        val reply = synchronized(this) {
            if (method == "GET") get(path, authed) else post(path, JSONObject(String(body).let { if (path == DEVICES) it.replace("\\u", "u") else it }), authed)
        } ?: return
        val data = reply.body.toByteArray()
        val cookie = reply.cookie?.let { "Set-Cookie: SessionID=$it; path=/\r\n" }.orEmpty()
        val head = "HTTP/1.1 ${reply.status} X\r\n${cookie}Content-Length: ${data.size}\r\nConnection: close\r\n\r\n"
        socket.getOutputStream().apply { write(head.toByteArray() + data) }.flush()
    }

    private fun line(input: InputStream): String {
        val found = ByteArrayOutputStream()
        while (true) {
            val byte = input.read()
            check(byte >= 0)
            if (byte == '\n'.code) return found.toString("UTF-8").trimEnd('\r')
            found.write(byte)
        }
    }

    private fun fresh(): Map<String, Any> {
        csrf = Csrf(UUID.randomUUID().toString(), UUID.randomUUID().toString())
        return mapOf("csrf_param" to csrf.param, "csrf_token" to csrf.token)
    }

    private fun json(vararg fields: Pair<String, Any>, cookie: String? = null) =
        Reply("while(1); /*${toJson(mapOf(*fields) + fresh())}*/", cookie = cookie)

    private fun get(path: String, authed: Boolean): Reply {
        calls += Call("GET", path, null)
        return when {
            foreign -> Reply("<html>another device</html>")
            path == "/" || path == "/html/advance.html" -> {
                fresh()
                Reply("<meta name=\"csrf_param\" content=\"${csrf.param}\"/>\n" +
                    "<meta name=\"csrf_token\" content=\"${csrf.token}\"/>")
            }
            path == WAN && authed -> Reply("while(1); /*[${wans().joinToString(",") { toJson(it) }}]*/")
            !authed -> Reply("", 404)
            path == DEVICES -> list(hosts.map(::fields))
            path == RULES -> list(rules)
            path == CLOCK -> {
                val time = clock().truncatedTo(ChronoUnit.SECONDS).plusNanos(1).toString().take(19) // with its seconds
                Reply("while(1); /*${toJson(mapOf("CurrentLocalTime" to "$time+02:00", "Status" to clockStatus))}*/")
            }
            path == WIFI -> list(
                listOf(
                    wifi(WIFI_ID, allowed != null, allowed ?: resting, wifiPolicy),
                    wifi(WIFI_ID.replace("1.", "2."), false, emptyList()), // the guest network, turned off
                ),
            )
            path.startsWith(GUEST) -> list(listOfNotNull(guest?.let { if ("showpass=true" in path) it else it + ("WpaPreSharedKey" to "********") }))
            path == LAN -> list(listOf(lan))
            path == PORTS && counts -> list(traffic.keys.filter { it != "WIFI" }.map { counters(it) + ("ID" to it) })
            path == LOG && journalLevel != null ->
                Reply("while(1); /*${toJson(mapOf("LogContent" to journal.toList().joinToString("\n"), "DisplayLevel" to journalLevel!!, "DisplayType" to 0))}*/")
            path == AIR_COUNTS && counts -> list(listOf(counters("WIFI") + ("name" to "example")))
            else -> Reply("", 404)
        }
    }

    private fun list(items: List<Map<String, Any>>) = Reply("while(1); /*${toJson(items)}*/")

    private fun fields(host: Host) = mapOf(
        "ID" to "InternetGatewayDevice.LANDevice.1.Hosts.Host.${host.mac.takeLast(2).toInt(16)}.", "ActualName" to host.label, "HostName" to host.name,
        "MACAddress" to host.mac, "IPAddress" to host.ip, "Active46" to host.active, "Active" to host.active,
        "AddressSource" to "DHCP", "LeaseTime" to "7260", "Layer2Interface" to host.port, "ParentControl" to false,
        "MacFilterID" to if (host.ruled) "InternetGatewayDevice.X" else "",
    ) + listOfNotNull(host.signal?.let { "Rssi" to "$it" })

    private fun wifi(id: String, on: Boolean, macs: List<String>, policy: Int = 1) = mapOf(
        "ID" to id, "FrequencyBand" to "2.4GHz", "Name" to "x", "SSID" to "example", "MACAddressControlEnabled" to on,
        "MacFilterPolicy" to policy, "MACAddresses" to macs.map { mapOf("MACAddress" to it) },
    )

    private fun wans(): List<Map<String, Any>> {
        val up = downPolls-- <= 0
        val main = mapOf(
            "ID" to WAN_ID, "Name" to "INTERNET_TR069_R_PTM2", "AccessStatus" to "Up",
            "ConnectionType" to "PPP_Routed", "ConnectionStatus" to if (up) "Connected" else "Connecting",
            "IPv4Addr" to if (up) ip else "", "ServiceList" to "INTERNET_TR069", "IsDefault" to 1,
            "Username" to "SECRET-USER", "Password" to "SECRET-PPP",
        )
        return listOf(main) + extraWans
    }

    /** Null means: hang up without an answer. */
    private fun post(path: String, body: JSONObject, authed: Boolean): Reply? {
        val action = body.text("action").ifEmpty { null }
        calls += Call("POST", path, action)
        val sent = body.getJSONObject("csrf").let { Csrf(it.text("csrf_param"), it.text("csrf_token")) }
        if (path != LOGIN && !authed) return Reply("", 404)
        if (rejectTokens > 0 || sent != csrf) {
            rejectTokens--
            return json("errcode" to 1)
        }
        val data = body.optJSONObject("data")
        when {
            path == LOGIN -> return login(data!!, sent)
            path == LOGOUT -> session = null
            path == WAN && action == "pppreset" -> {
                if (data?.text("ID") != WAN_ID) return json("errcode" to 9003)
                downPolls = pollsWhenDown
                nextIps.removeFirstOrNull()?.let { ip = it }
                if (expireAfterReset) session = null
                expireAfterReset = false
                if (dropResetReply) return null
            }
            path == RULES -> {
                if (action!! in ignored) return json("errcode" to 0)
                val code = changeRule(action, data!!)
                return if (lostReplies.remove(action)) null else json("errcode" to code)
            }
            path == DEVICES && action == "update" -> {
                val code = changeHost(data!!.plain())
                return if (namesFault == "no answer" || namesFault == "lost") null else json("errcode" to code)
            }
            path == WIFI -> {
                val lost = wifiFault == "no answer"
                val code = changeWifi(data!!)
                if (lost) wifiFault = ""
                return if (lost) null else json("errcode" to code)
            }
            path == GUEST || path == LAN -> {
                val lost = fault == "no answer"
                val code = data!!.plain().let { if (path == GUEST) changeGuest(it) else changeLan(it) }
                fault = ""
                return if (lost) null else json("errcode" to code)
            }
            path == WAN && action == "trigger" -> {
                if (data?.text("Path") != WAN_ID || data.text("Trigger") != "2") return json("errcode" to 9003)
                if (connectWorks) downPolls = 0
            }
            path == REBOOT -> {
                session = null
                asleep = restarts
            }
            else -> return Reply("", 404)
        }
        return json("errcode" to 0)
    }

    /** As the real one answered: letters, digits and hyphens, and no name twice. */
    private fun changeHost(data: Map<String, Any>): Int {
        val host = hosts.firstOrNull { fields(it)["ID"] == data["ID"] } ?: return 9003
        val label = data["ActualName"] as String
        if (data + ("ActualName" to host.label) != fields(host).toMap()) return 9003
        if (namesFault == "refused" || !Regex("[A-Za-z0-9-]{1,64}").matches(label)) return 9003
        if (hosts.any { it !== host && it.label.equals(label, ignoreCase = true) }) return 9003
        if (namesFault != "ignored" && namesFault != "lost") host.label = if (namesFault == "mangled") label.lowercase() else label
        return 0
    }

    private fun login(data: JSONObject, sent: Csrf): Reply {
        // Worked out here again on purpose, so that a mistake in the app's own copy shows.
        val inner = Base64.getEncoder().encodeToString(sha256(PASSWORD.toByteArray()).toByteArray())
        val good = sha256("$USER$inner${sent.param}${sent.token}".toByteArray())
        if (failures >= 3) return json("errorCategory" to "Three_time_err")
        if (data.text("UserName") != USER || data.text("Password") != good) {
            failures++
            return json("errorCategory" to "user_pass_err")
        }
        if (otherAdmin || session != null) return json("errorCategory" to "Duplicate_login")
        return UUID.randomUUID().toString().let {
            session = it
            json("errorCategory" to "ok", cookie = it)
        }
    }

    companion object {
        const val USER = "admin"
        const val PASSWORD = "pässword-1"
        const val WAN = "/api/ntwk/wan"
        const val LOGIN = "/api/system/user_login"
        const val LOGOUT = "/api/system/user_logout"
        const val REBOOT = "/api/service/reboot.cgi"
        const val DEVICES = "/api/system/HostInfo"
        const val RULES = "/api/ntwk/macfilter"
        const val CLOCK = "/api/ntwk/sntp"
        const val WIFI = "/api/ntwk/wlanfilterone"
        const val GUEST = "/api/ntwk/wlan_ssids"
        const val LAN = "/api/ntwk/lan_server"
        const val PORTS = "/api/ntwk/lan_info"
        const val AIR_COUNTS = "/api/ntwk/wifi_info"
        const val LOG = "/api/system/loginfo"
        const val WIFI_ID = "InternetGatewayDevice.LANDevice.1.WLANConfiguration.1."
        const val PHONE_IP = "192.168.1.8"
        const val PC = "00:00:5E:00:53:01"
        const val PHONE = "00:00:5E:00:53:02"
        const val TV = "00:00:5E:00:53:03"
        const val KID = "02:00:5E:00:53:05" // made up by the phone
        const val KID_CABLE = "00:00:5E:00:53:08"
        const val STRANGER = "00:00:5E:00:53:77"

        /** A link that the page of the Windows program made in a browser, with example names. */
        const val HANDOVER = "eyJ2IjoxLCJuYW1lcyI6eyIwMDowMDo1RTowMDo1MzowMiI6Itij2K3ZhdivIiwiMDA6MDA6NUU6MDA6NTM6MDMiOiLYo9it2YXYryIsIjAwOjAwOjVFOjAwOjUzOjA0Ijoi2KfZhNiq2YTZitmB2LLZitmI2YYgLyBUVisg8J-TuiJ9LCJwcm90ZWN0ZWQiOlsiMDA6MDA6NUU6MDA6NTM6MDIiLCIwMDowMDo1RTowMDo1MzowMSJdfQ"
        const val HANDOVER_LINK = "intent://names?book=$HANDOVER#Intent;scheme=weip;package=io.github.wewe00220033.weip;" +
            "S.browser_fallback_url=https%3A%2F%2Fgithub.com%2Fwewe00220033%2Fwe-ip-changer%2Ftree%2Fandroid%23readme;end"
        const val WAN_ID = "InternetGatewayDevice.WANDevice.2.WANConnectionDevice.1.WANPPPConnection.1."

        private fun secureServer(): SSLServerSocket {
            // Newer versions of Java refuse the router's old encryption unless told otherwise.
            Security.setProperty("jdk.tls.disabledAlgorithms", "")
            val secret = "test-only".toCharArray()
            val store = KeyStore.getInstance("PKCS12").apply {
                FakeRouter::class.java.classLoader!!.getResourceAsStream("fake-router.p12").use { load(it, secret) }
            }
            val keys = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm()).apply { init(store, secret) }
            val context = SSLContext.getInstance("TLS").apply { init(keys.keyManagers, null, null) }
            val address = InetAddress.getByName("127.0.0.1")
            return (context.serverSocketFactory.createServerSocket(0, 50, address) as SSLServerSocket).apply {
                enabledProtocols = arrayOf("TLSv1.2")
                enabledCipherSuites = arrayOf("TLS_RSA_WITH_AES_128_CBC_SHA", "TLS_RSA_WITH_AES_256_CBC_SHA")
            }
        }
    }
}

/** Keeps the login in memory. */
class FakeLogins(var saved: Login? = null) : Logins {
    override fun load() = saved
    override fun save(login: Login) { saved = login }
    override fun forget() { saved = null }
}

/** Keeps the book in memory. */
class FakeBooks(var book: Book = Book()) : Books {
    val kept = mutableListOf<List<WifiList>>()
    override fun load() = book
    override fun save(book: Book) { this.book = book }
    override fun keepWifi(lists: List<WifiList>) { kept += lists }
    var open: String? = null // as in the file
    override fun wifiOpen() = open?.let(WifiOpen::of)
    var dns: List<String>? = null
    override fun dnsBefore() = dns
    override fun noteDnsBefore(servers: List<String>) { dns = servers }
    var traffic: String? = null
    override fun traffic() = traffic
    override fun noteTraffic(text: String) { traffic = text }
    var presence: String? = null
    override fun presence() = presence
    override fun notePresence(text: String) { presence = text }
    var hours: String? = null
    override fun hours() = hours
    override fun noteHours(text: String) { hours = text }
    override fun noteWifiOpen(open: WifiOpen) { this.open = if (open.lists.isEmpty()) null else open.toText() }
}

/** Time that passes at once. `onSleep` can act in the middle of a job. */
class FakePace(var onSleep: (FakePace) -> Unit = {}) : Pace() {
    private var time = 0.0

    /** A Monday evening. */
    var start: LocalDateTime = LocalDateTime.of(2026, 3, 2, 20, 0)

    override fun now() = time
    override fun clock(): LocalDateTime = start.plusSeconds(time.toLong())
    override fun moment() = clock().atZone(ZoneId.systemDefault()).toEpochSecond()

    override fun sleep(seconds: Int) {
        if (seconds > 0) onSleep(this)
        super.sleep(0) // notices a cancel
        time += seconds
    }
}
