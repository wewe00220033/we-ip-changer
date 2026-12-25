package weip

/** Takes private values out of text that may leave this phone: the steps that somebody copies into
 * a comment, and a report on GitHub.
 *
 * On the screen everything stays readable. An address becomes [IP-1], and the same address gets
 * the same number again, so that a reader still sees whether it changed. Keep one for each text. */
class Cleaner(private val secrets: Collection<String> = emptyList(), private val names: Collection<String> = emptyList()) {
    private val numbers = mutableMapOf<String, Int>()

    fun clean(text: String): String {
        var value = text
        for (secret in secrets) if (secret.isNotEmpty()) value = value.replace(secret, "[password]")
        value = BARE_MAC.replace(MAC.replace(value, "[MAC]"), "[MAC]")
        value = IPV4.replace(value) { found ->
            // Every home has the same addresses inside, and they tell which router was meant.
            if (kindOf(cleanIpv4(found.value)) in listOf(Kind.PUBLIC, Kind.CGNAT)) number(cleanIpv4(found.value)) else found.value
        }
        value = IPV6.replace(value) { if (isIpv6(it.value)) number(it.value.lowercase()) else it.value }
        // The longest first, or "Mona" would leave the rest of "Mona's TV" behind.
        for (name in names.filter { it.length > 1 }.sortedByDescending { it.length }) {
            value = Regex("(?<![\\p{L}\\p{N}_])${Regex.escape(name)}(?![\\p{L}\\p{N}_])").replace(value, "[device]")
        }
        return value
    }

    private fun number(address: String) = "[IP-${numbers.getOrPut(address) { numbers.size + 1 }}]"

    /** Worked out here, because Java's own reader may ask the network about a text it cannot read. */
    private fun isIpv6(text: String): Boolean {
        val short = text.windowed(2).count { it == "::" }
        val groups = text.split(":").count { it.isNotEmpty() }
        return if (short == 0) groups == 8 else short == 1 && groups in 1..7
    }

    private companion object {
        val MAC = Regex("(?<![0-9A-Fa-f:-])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:-])")
        val BARE_MAC = Regex("(?<![0-9A-Za-z])(?=[0-9A-Fa-f]*[0-9])[0-9A-Fa-f]{12}(?![0-9A-Za-z])")
        val IPV4 = Regex("(?<![0-9.])[0-9]{1,3}(?:\\.[0-9]{1,3}){3}(?![0-9.]*[0-9])")
        val IPV6 = Regex("(?<![0-9A-Za-z:.])[0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7}(?![0-9A-Za-z:])")
    }
}

/** A new issue on GitHub that the user reads and sends themselves. The app sends nothing: it only
 * makes a link. */
object Report {
    const val MOST = 6000 // characters after the question mark; GitHub refuses much longer links
    private const val PAGE = "https://github.com/${Updates.PROJECT}/issues/new"

    /** `question` is for the user to answer, and `steps` must have been cleaned. */
    fun body(question: String, app: String, system: String, steps: List<String>) =
        "$question\n\n\n---\n$app · ${ROUTERS.first().title} · $system\n\n```text\n${steps.joinToString("\n").ifEmpty { "-" }}\n```\n"

    /** The oldest steps are left out when the link would be too long. */
    fun link(title: String, body: String): String {
        val fence = "```text\n"
        val head = body.substringBefore(fence) + fence
        var steps = body.substringAfter(fence)
        while (true) {
            val query = "title=${encoded(title)}&body=${encoded(head + steps)}"
            if (query.length <= MOST || steps.count { it == '\n' } <= 2) return "$PAGE?$query"
            steps = steps.substringAfter("\n")
        }
    }

    private fun encoded(text: String) = java.net.URLEncoder.encode(text, "UTF-8").replace("+", "%20")
}
