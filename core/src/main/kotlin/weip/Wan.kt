package weip

/** A router-independent view of internet connections, and choosing the right one.
 *
 * Selection rules adapted from huawei-wan-reconnect (MIT, (c) 2026 back1ply). */

enum class Kind { NONE, CGNAT, PRIVATE, PUBLIC }

private fun parts(ip: String): List<Int>? = ip.split(".")
    .map { part -> part.takeIf { it.length in 1..3 && it.all { c -> c in '0'..'9' } }?.toInt() ?: return null }
    .takeIf { it.size == 4 && it.all { n -> n <= 255 } }

/** The address, or "" when it is missing, malformed or 0.0.0.0. */
fun cleanIpv4(value: String?): String {
    val numbers = parts(value.orEmpty().trim()) ?: return ""
    return if (numbers.all { it == 0 }) "" else numbers.joinToString(".")
}

/** Only 100.64 to 100.127 is CGNAT, not all of 100.x. */
fun kindOf(ip: String): Kind {
    val (a, b) = parts(ip) ?: return Kind.NONE
    return when {
        a == 100 && b in 64..127 -> Kind.CGNAT
        a == 10 || a == 127 || a == 172 && b in 16..31 || a == 192 && b == 168 || a == 169 && b == 254 -> Kind.PRIVATE
        else -> Kind.PUBLIC
    }
}

/** An address inside the house, with or without a port. Names are refused: they can lead anywhere. */
fun isHome(host: String): Boolean {
    val address = host.substringBefore(":")
    val port = host.substringAfter(":", "443").toIntOrNull()
    return port in 1..65535 && cleanIpv4(address) == address && kindOf(address) == Kind.PRIVATE
}

/** Routers also report the PPPoE user name and password. There is deliberately no field for
 * them, so they can never reach the screen or a log. */
data class Connection(
    val id: String,
    val name: String,
    val isPpp: Boolean,
    val carriesInternet: Boolean,
    val status: String,
    val connected: Boolean,
    val ipv4: String,
    val linkUp: Boolean = true,
    val default: Boolean = false,
) {
    val online get() = connected && ipv4.isNotEmpty()
    val kind get() = kindOf(ipv4)
}

/** The one connection to act on. */
fun pick(connections: List<Connection>): Connection {
    var found = connections.filter { it.isPpp && it.carriesInternet && it.online }
    if (found.size > 1) found = found.filter { it.default }.ifEmpty { found }
    if (found.size > 1) throw AppError(Text.WAN_SEVERAL, connections.joinToString { it.name })
    return found.firstOrNull() ?: throw AppError(Text.WAN_NONE)
}
