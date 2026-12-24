package weip

import java.net.URL
import java.util.concurrent.Callable
import java.util.concurrent.Executors

/** `ip` is null unless enough independent services agree on it. */
data class PublicIp(val ip: String?, val online: Boolean, val warp: Boolean = false)

fun interface Lookup {
    fun ask(): PublicIp
}

/** Asks independent services for our public IPv4 and requires several to agree. */
class PublicLookup(
    private val sources: List<String> = SOURCES,
    private val votes: Int = 2,
    private val fetch: (String) -> String?,
) : Lookup {
    override fun ask(): PublicIp {
        val pool = Executors.newFixedThreadPool(sources.size)
        val bodies = try {
            pool.invokeAll(sources.map { Callable { fetch(it) } }).map { it.get() }
        } finally {
            pool.shutdown()
        }
        val answers = bodies.map { addressIn(it.orEmpty()) }.filter { it.isNotEmpty() }
        val top = answers.groupingBy { it }.eachCount().maxByOrNull { it.value }
        return PublicIp(
            ip = top?.takeIf { it.value >= votes }?.key,
            online = answers.isNotEmpty(),
            warp = bodies.any { WARP.containsMatchIn(it.orEmpty()) },
        )
    }

    companion object {
        val SOURCES = listOf(
            "https://api.ipify.org",
            "https://checkip.amazonaws.com",
            "https://ifconfig.me/ip",
            "https://www.cloudflare.com/cdn-cgi/trace",
        )
        private val TRACE = Regex("""^ip=(\S+)""", RegexOption.MULTILINE)
        private val WARP = Regex("^warp=(on|plus)", RegexOption.MULTILINE)

        /** Accepts a bare address or Cloudflare's `ip=...` lines. */
        fun addressIn(body: String) = cleanIpv4(TRACE.find(body)?.groupValues?.get(1) ?: body)

        /** The body, or null: a service that fails in any way just loses its vote. */
        fun fetcher(net: Net, timeoutSeconds: Int = 10): (String) -> String? = { url ->
            try {
                val connection = net.open(URL(url))
                try {
                    connection.connectTimeout = timeoutSeconds * 1000
                    connection.readTimeout = timeoutSeconds * 1000
                    connection.useCaches = false
                    connection.setRequestProperty("User-Agent", "curl/8")
                    connection.setRequestProperty("Connection", "close")
                    connection.inputStream.use { stream ->
                        val buffer = ByteArray(4096)
                        var size = 0
                        while (size < buffer.size) {
                            val read = stream.read(buffer, size, buffer.size - size)
                            if (read < 0) break
                            size += read
                        }
                        String(buffer, 0, size, Charsets.US_ASCII)
                    }
                } finally {
                    connection.disconnect()
                }
            } catch (e: Exception) {
                null
            }
        }
    }
}
