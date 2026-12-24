package weip

import java.net.HttpURLConnection
import java.net.URL

/** Pretend web pages, for the tests of updates. Everything else answers 404. */
class FakeWeb(private val pages: Map<String, ByteArray>) : Net {
    override fun open(url: URL) = object : HttpURLConnection(url) {
        private val page = pages[url.toString()]
        override fun connect() = Unit
        override fun disconnect() = Unit
        override fun usingProxy() = false
        override fun getResponseCode() = if (page == null) 404 else 200
        override fun getInputStream() = page!!.inputStream()
    }

    companion object {
        const val LIST = "https://api.github.com/repos/${Updates.PROJECT}/releases?per_page=50"

        fun address(version: String) =
            "https://github.com/${Updates.PROJECT}/releases/download/${Updates.TAG}$version/${Updates.FILE}"

        fun entry(tag: String, file: ByteArray, sum: String = sha256(file), draft: Boolean = false) =
            """{"tag_name":"$tag","draft":$draft,"prerelease":true,"assets":[{"name":"${Updates.FILE}.sha256"},""" +
                """{"name":"${Updates.FILE}","size":${file.size},"digest":"sha256:$sum"}]}"""

        /** A site that offers one version of the app. */
        fun offering(version: String, file: ByteArray, sum: String = sha256(file)) = FakeWeb(
            mapOf(LIST to "[${entry(Updates.TAG + version, file, sum)}]".toByteArray(), address(version) to file),
        )
    }
}
