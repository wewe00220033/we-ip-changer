package weip

import java.io.ByteArrayOutputStream
import java.io.IOException
import java.net.InetSocketAddress
import java.net.Socket
import org.json.JSONException
import org.json.JSONObject

/** The program on the computer at home, which this app keeps the same cuts around the prayers with.
 * Its page for phones gives the address, such as http://192.168.1.5:8080, and a key that opens
 * nothing else there. Everything stays between the two, on the network at home. */
class Computer(val at: String, private val key: String) {
    /** What both have together now. `ready` says whether the program is linked to the router. */
    class Answer(val book: PrayerBook, val ready: Boolean)

    fun same(at: String, key: String) = this.at == at && this.key == key

    /** Throws an `AppError`: that it is turned off or not at home is the usual one. */
    fun together(book: PrayerBook, net: Net): Answer {
        val (status, body) = try {
            net.socket().use { ask(it, toJson(book.toMap()).toByteArray()) }
        } catch (e: IOException) {
            throw AppError(Text.COMPUTER_SILENT)
        }
        if (status == 401) throw AppError(Text.COMPUTER_KEY)
        if (status != 200) throw AppError(Text.COMPUTER_SILENT)
        return try {
            val saved = JSONObject(body)
            Answer(PrayerBook.read(saved.getJSONObject("prayers")), saved.getBoolean("ready"))
        } catch (e: JSONException) { // it says what is wrong with its own file on its own screen
            throw AppError(Text.HANDOVER_DAMAGED)
        }
    }

    /** By hand, because Android has unencrypted connections turned off for the whole app. */
    private fun ask(line: Socket, body: ByteArray): Pair<Int?, String> {
        val (host, port) = at.removePrefix("http://").split(":").let { it[0] to (it.getOrNull(1)?.toInt() ?: 80) }
        line.connect(InetSocketAddress(host, port), PATIENCE)
        line.soTimeout = PATIENCE
        val head = listOf(
            "POST /api/prayer/override HTTP/1.0", "Host: $host:$port", "X-WE-IP: 1", "X-WE-IP-Key: $key",
            "Content-Type: application/json", "Content-Length: ${body.size}", "", "",
        )
        line.getOutputStream().run {
            write(head.joinToString("\r\n").toByteArray() + body)
            flush()
        }
        val found = ByteArrayOutputStream()
        val part = ByteArray(8192)
        while (found.size() < MOST) {
            val size = line.getInputStream().read(part)
            if (size < 0) break
            found.write(part, 0, size)
        }
        val text = found.toString("UTF-8")
        return text.substringBefore("\r\n").split(" ").getOrNull(1)?.toIntOrNull() to text.substringAfter("\r\n\r\n", "")
    }

    private companion object {
        const val PATIENCE = 4_000 // milliseconds
        const val MOST = 2_000_000
    }
}
