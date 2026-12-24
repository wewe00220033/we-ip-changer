package weip

import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.net.URL
import org.json.JSONArray
import org.json.JSONObject

/** "0.1.10" is newer than "0.1.9". Null when it is not a version. */
private fun numbers(version: String): List<Int>? =
    version.split(".").map { it.toIntOrNull()?.takeIf { n -> n >= 0 } ?: return null }

fun isNewer(version: String, than: String): Boolean {
    val new = numbers(version) ?: return false
    val old = numbers(than) ?: return false
    for (i in 0 until maxOf(new.size, old.size)) {
        val difference = new.getOrElse(i) { 0 } - old.getOrElse(i) { 0 }
        if (difference != 0) return difference > 0
    }
    return false
}

class Release(val version: String, val url: String, val size: Int, val sha256: String)

/** The project's published releases. Who signed the file is checked by the app, not here. */
class Updates(private val net: Net, private val project: String = PROJECT) {
    /** The newest release for Android, or null when there is none. */
    fun newest(): Release? {
        val reply = get("https://api.github.com/repos/$project/releases?per_page=50") { read(it, LIST_LIMIT) }
        val list = unwrapJson(reply.toString(Charsets.UTF_8)) as? JSONArray ?: throw AppError(Text.REPLY_UNREADABLE)
        return (0 until list.length()).mapNotNull { list.optJSONObject(it) }.mapNotNull(::release)
            .reduceOrNull { best, next -> if (isNewer(next.version, best.version)) next else best }
    }

    private fun release(item: JSONObject): Release? {
        val tag = item.text("tag_name")
        val version = tag.removePrefix(TAG)
        if (version == tag || numbers(version) == null || item.optBoolean("draft")) return null
        val files = item.optJSONArray("assets") ?: return null
        val file = (0 until files.length()).mapNotNull { files.optJSONObject(it) }
            .firstOrNull { it.text("name") == FILE } ?: return null
        val sum = file.text("digest").removePrefix("sha256:")
        val size = file.optInt("size")
        if (sum.length != 64 || size !in 1..FILE_LIMIT) return null
        // The address is made here and not taken from the reply, so it can only be this project's.
        return Release(version, "https://github.com/$project/releases/download/$tag/$FILE", size, sum)
    }

    /** Leaves nothing behind unless the file is complete and unchanged. */
    fun download(release: Release, target: File) {
        val data = get(release.url) { read(it, release.size) }
        if (data.size != release.size || sha256(data) != release.sha256) throw AppError(Text.UPDATE_DAMAGED)
        target.writeBytes(data)
    }

    private fun <T> get(url: String, use: (InputStream) -> T): T {
        try {
            val connection = net.open(URL(url))
            try {
                connection.connectTimeout = 15_000
                connection.readTimeout = 30_000
                connection.useCaches = false
                connection.setRequestProperty("User-Agent", "we-ip-changer")
                if (connection.responseCode != 200) throw IOException("HTTP ${connection.responseCode}")
                return connection.inputStream.use(use)
            } finally {
                connection.disconnect()
            }
        } catch (e: IOException) {
            throw AppError(Text.UPDATE_UNREACHABLE, e.message ?: e.javaClass.simpleName)
        }
    }

    private fun read(stream: InputStream, limit: Int): ByteArray {
        val data = ByteArrayOutputStream()
        val part = ByteArray(16 * 1024)
        while (true) {
            val count = stream.read(part)
            if (count < 0) return data.toByteArray()
            data.write(part, 0, count)
            if (data.size() > limit) throw IOException("too long")
        }
    }

    companion object {
        const val PROJECT = "wewe00220033/we-ip-changer"

        /** Where the code of this app can be read and improved. */
        const val PAGE = "https://github.com/$PROJECT/tree/android"
        const val TAG = "android-v"
        const val FILE = "we-ip-changer.apk"
        private const val LIST_LIMIT = 4 * 1024 * 1024
        private const val FILE_LIMIT = 50 * 1024 * 1024
    }
}
