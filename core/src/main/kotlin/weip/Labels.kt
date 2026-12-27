package weip

/** The user's names for devices, in a form that the router keeps.
 *
 * The HG630 V2 has one name for each device. It takes only letters from A to Z, digits and hyphens,
 * at most 64 of them, and never the same name twice. So a name gets an ending that says how it is
 * written, and a number, because one person may have several devices:
 *
 *     Sam            Sam-weip1, Sam-weip2
 *     Sam Phone      Sam-Phone-weips1
 *     أحمد           ypg6hty-weipa1, which is base32 of Windows-1256 ("u": of UTF-8)
 *     no name        Galaxy-A12-weipn1: the user took the name away
 *
 * The Windows program reads and writes the same, so a name given in one place is there in the other. */
object Labels {
    private const val MOST = 64
    private const val DIGITS = "abcdefghijklmnopqrstuvwxyz234567"
    private const val NONE = "n"
    private const val SPACED = "s"
    private const val ARABIC = "a"
    private const val UNICODE = "u"
    private val PLAIN = Regex("[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*")
    private val WORDS = Regex("[A-Za-z0-9]+(?: [A-Za-z0-9]+)*")
    private val LABEL = Regex("(.+)-weip([saun]?)([1-9][0-9]?)")

    /** Null for a name that is too long for the router. `taken` are the others, in small letters. */
    fun write(name: String, taken: Set<String> = emptySet()): String? =
        forms(name).minByOrNull { it.first.length }?.let { (body, kind) -> free(body, kind, taken) }

    /** For a device without a name of the user's own, in place of one that it had. */
    fun writeNone(host: String, taken: Set<String> = emptySet()): String? {
        val body = Regex("[A-Za-z0-9]+").findAll(host).joinToString("-") { it.value }.take(40).trim('-')
        return free(body.ifEmpty { "device" }, NONE, taken)
    }

    /** The name, "" where the user took it away, and null for what these programs never wrote. */
    fun read(label: String): String? {
        val (body, kind) = LABEL.matchEntire(label)?.destructured ?: return null
        val name = when (kind) {
            NONE -> return ""
            ARABIC -> bytes(body)?.joinToString("") { letter(it) }
            UNICODE -> bytes(body)?.toString(Charsets.UTF_8)
            SPACED -> body.replace('-', ' ')
            else -> body
        } ?: return null
        // Written again it must be the same, or it only looked like one of these.
        val fine = if (kind == UNICODE) base32(name.toByteArray()) == body else (body to kind) in forms(name)
        return if (fine) tidyName(name).ifEmpty { null } else null
    }

    private fun forms(name: String): List<Pair<String, String>> = when {
        name.isEmpty() -> emptyList()
        PLAIN.matches(name) -> listOf(name to "")
        WORDS.matches(name) -> listOf(name.replace(' ', '-') to SPACED)
        else -> listOfNotNull(arabic(name)?.let { base32(it) to ARABIC }, base32(name.toByteArray()) to UNICODE)
    }

    /** The first one that no other device has. The router does not see capitals as different. */
    private fun free(body: String, kind: String, taken: Set<String>) =
        (1..99).asSequence().map { "$body-weip$kind$it" }.firstOrNull { it.lowercase() !in taken }?.takeIf { it.length <= MOST }

    private fun base32(data: ByteArray): String {
        val bits = data.joinToString("") { (it.toInt() and 0xFF).toString(2).padStart(8, '0') }
        return bits.chunked(5).joinToString("") { DIGITS[it.padEnd(5, '0').toInt(2)].toString() }
    }

    private fun bytes(body: String): ByteArray? {
        if (body.any { it !in DIGITS }) return null
        val bits = body.map { DIGITS.indexOf(it).toString(2).padStart(5, '0') }.joinToString("")
        return bits.chunked(8).filter { it.length == 8 }.map { it.toInt(2).toByte() }.toByteArray()
    }

    private fun letter(byte: Byte) = (byte.toInt() and 0xFF).let { if (it < 0x80) it.toChar() else WINDOWS_1256[it - 0x80] }.toString()

    private fun arabic(name: String): ByteArray? = name.map { c ->
        if (c.code < 0x80) c.code.toByte() else WINDOWS_1256.indexOf(c).takeIf { it >= 0 }?.let { (it + 0x80).toByte() } ?: return null
    }.toByteArray()
}

/** Its upper half, written out because not every phone has to know it. */
private const val WINDOWS_1256 =
    "\u20AC\u067E\u201A\u0192\u201E\u2026\u2020\u2021\u02C6\u2030\u0679\u2039\u0152\u0686\u0698\u0688" +
    "\u06AF\u2018\u2019\u201C\u201D\u2022\u2013\u2014\u06A9\u2122\u0691\u203A\u0153\u200C\u200D\u06BA" +
    "\u00A0\u060C\u00A2\u00A3\u00A4\u00A5\u00A6\u00A7\u00A8\u00A9\u06BE\u00AB\u00AC\u00AD\u00AE\u00AF" +
    "\u00B0\u00B1\u00B2\u00B3\u00B4\u00B5\u00B6\u00B7\u00B8\u00B9\u061B\u00BB\u00BC\u00BD\u00BE\u061F" +
    "\u06C1\u0621\u0622\u0623\u0624\u0625\u0626\u0627\u0628\u0629\u062A\u062B\u062C\u062D\u062E\u062F" +
    "\u0630\u0631\u0632\u0633\u0634\u0635\u0636\u00D7\u0637\u0638\u0639\u063A\u0640\u0641\u0642\u0643" +
    "\u00E0\u0644\u00E2\u0645\u0646\u0647\u0648\u00E7\u00E8\u00E9\u00EA\u00EB\u0649\u064A\u00EE\u00EF" +
    "\u064B\u064C\u064D\u064E\u00F4\u064F\u0650\u00F7\u0651\u00F9\u0652\u00FB\u00FC\u200E\u200F\u06D2"
