package weip

import java.io.IOException
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.SocketTimeoutException
import java.security.SecureRandom

// Two settings of the whole home: the guest Wi-Fi, and who turns names into addresses (DNS).

/** The second network of the router. Only its switch is ever changed. `raw` is everything as the
 * router sent it, its password included. */
class GuestWifi(internal val raw: Map<String, Any>) {
    val on get() = raw["Enable"] == true

    /** Are the guests kept away from each other? */
    val apart get() = raw["IsolateControl"] == true

    val open get() = raw["SecMode"] == "None"

    /** WEP, which this router starts with, is broken within minutes. */
    val safe get() = raw["SecMode"].toString() in SAFE && raw["WpaPreSharedKey"].toString().length >= 8

    fun switched(on: Boolean) = GuestWifi(raw + ("Enable" to on))

    fun sameAs(other: GuestWifi) =
        listOf("ID", "Enable", "Ssid", "SecMode", "WpaPreSharedKey", "IsolateControl", "HideBroadcast").all { raw[it] == other.raw[it] }

    private companion object {
        val SAFE = setOf("11i", "WPAand11i") // the router's names for WPA2, and for WPA and WPA2 together
    }
}

/** Free servers that do not answer for harmful or adult sites, from their makers' own pages. */
enum class Protective(vararg servers: String) {
    CLOUDFLARE("1.1.1.3", "1.0.0.3"),
    ADGUARD("94.140.14.15", "94.140.15.16"),
    OPENDNS("208.67.222.123", "208.67.220.123");

    val servers = servers.toList()
}

/** What the router tells every device to use. This belongs to the home network, and has nothing to
 * do with the line of the provider or its login. */
class HomeDns(internal val raw: Map<String, Any>) {
    val automatic get() = raw["dnsmode"].toString().equals("true", ignoreCase = true)

    /** Two of them, or none while the router chooses by itself. */
    val servers get() = if (automatic) emptyList() else listOf(raw["DNSServerone"].toString(), raw["DNSServertwo"].toString())

    /** Null for anything but one of ours. */
    val choice get() = Protective.entries.firstOrNull { it.servers == servers }

    /** Does the router give out addresses at all? Otherwise nobody would hear of this. */
    val used get() = raw["ServerEnable"] == true

    /** Without any, the router chooses by itself. */
    fun with(servers: List<String>) = HomeDns(
        raw + if (servers.isEmpty()) {
            mapOf("dnsmode" to "true")
        } else {
            mapOf("dnsmode" to "false", "DNSServerone" to servers[0], "DNSServertwo" to servers[1])
        },
    )

    fun sameAs(other: HomeDns) = servers == other.servers && others == other.others

    /** What must stay as it was. */
    private val others get() = raw - setOf("dnsmode", "DNSServerone", "DNSServertwo")
}

/** Does this DNS server answer from here? Asked before the whole home depends on it. */
fun answers(server: String, socket: () -> DatagramSocket, port: Int = 53, timeoutMs: Int = 3000): Boolean {
    val number = ByteArray(2).also { SecureRandom().nextBytes(it) }
    val question = number + byteArrayOf(1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 7) + "example".toByteArray() + 3.toByte() + "com".toByteArray() + byteArrayOf(0, 0, 1, 0, 1)
    try {
        socket().use { line ->
            line.soTimeout = timeoutMs
            for (attempt in 1..2) { // one may get lost
                line.send(DatagramPacket(question, question.size, InetAddress.getByName(server), port))
                val packet = DatagramPacket(ByteArray(2048), 2048)
                try {
                    line.receive(packet)
                } catch (e: SocketTimeoutException) {
                    continue
                }
                val reply = packet.data
                // An answer to this question, without an error and with at least one address.
                return packet.length >= 12 && reply[0] == number[0] && reply[1] == number[1] && reply[2].toInt() and 0x80 != 0 &&
                    reply[3].toInt() and 0x0F == 0 && (reply[6].toInt() or reply[7].toInt()) != 0
            }
        }
    } catch (e: IOException) {
        // No way to it.
    }
    return false
}
