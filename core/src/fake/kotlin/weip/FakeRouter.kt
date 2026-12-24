package weip

import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.net.InetAddress
import java.net.Socket
import java.security.KeyStore
import java.security.Security
import java.util.Base64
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
    @Volatile var foreign = false // some other device, without the router's pages
    val nextIps = ArrayDeque<String>() // the address after each reset; empty keeps the same one
    val extraWans = mutableListOf<Map<String, Any>>()
    val calls: MutableList<Call> = java.util.Collections.synchronizedList(mutableListOf())

    val problems: MutableList<String> = java.util.Collections.synchronizedList(mutableListOf())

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
        val input = socket.getInputStream()
        val (method, path) = line(input).split(" ")
        val headers = generateSequence { line(input).ifEmpty { null } }
            .associate { it.substringBefore(":").lowercase() to it.substringAfter(":").trim() }
        val body = ByteArray(headers["content-length"]?.toInt() ?: 0)
        var size = 0
        while (size < body.size) size += input.read(body, size, body.size - size).also { check(it > 0) }
        val authed = session != null && "SessionID=$session" in headers["cookie"].orEmpty()
        val reply = synchronized(this) {
            if (method == "GET") get(path, authed) else post(path, JSONObject(String(body)), authed)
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
            else -> Reply("", 404)
        }
    }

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
            path != REBOOT -> return Reply("", 404)
        }
        return json("errcode" to 0)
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

/** Time that passes at once. `onSleep` can act in the middle of a job. */
class FakePace(var onSleep: (FakePace) -> Unit = {}) : Pace() {
    private var time = 0.0

    override fun now() = time

    override fun sleep(seconds: Int) {
        if (seconds > 0) onSleep(this)
        super.sleep(0) // notices a cancel
        time += seconds
    }
}
