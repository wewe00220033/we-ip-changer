package weip

import java.net.DatagramSocket
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.Socket
import java.net.URL
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocket
import javax.net.ssl.SSLSocketFactory
import javax.net.ssl.X509TrustManager

/** How to reach the network. The app ties every connection to Wi-Fi: when the internet drops,
 * a phone switches to mobile data, and its address there would look like a changed one. */
fun interface Net {
    fun open(url: URL): HttpURLConnection

    /** For questions to a DNS server. */
    fun datagram(): DatagramSocket = DatagramSocket()

    /** For the computer at home. */
    fun socket(): Socket = Socket()
}

fun sha256(data: ByteArray): String =
    MessageDigest.getInstance("SHA-256").digest(data).joinToString("") { hex(it.toInt() and 0xff, 2) }

/** Not `format`, which can use other digits when the phone's language has them. */
fun hex(number: Int, digits: Int) = number.toString(16).padStart(digits, '0')

/** For the router only, whose certificate is self-signed: the certificate seen when it was
 * linked is the only one accepted later. It is checked before anything is sent. */
class PinnedTls(private val expected: String?) : X509TrustManager {
    @Volatile var seen: String? = null
        private set

    @Volatile var mismatch = false
        private set

    val sockets: SSLSocketFactory by lazy {
        OldTls(SSLContext.getInstance("TLS").apply { init(null, arrayOf(this@PinnedTls), null) }.socketFactory)
    }

    override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
        val actual = sha256(chain[0].encoded)
        if (expected != null && expected != actual) {
            mismatch = true
            throw CertificateException("not the linked router")
        }
        seen = actual
    }

    override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) =
        throw CertificateException("not a server")

    override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
}

/** This old firmware offers only plain-RSA key exchange, which newer systems switch off. It is
 * switched on again here, for the router alone and never for the internet. */
private class OldTls(private val normal: SSLSocketFactory) : SSLSocketFactory() {
    private fun Socket.allowOld() = apply {
        this as SSLSocket
        val old = supportedCipherSuites.filter { it.startsWith("TLS_RSA_WITH_AES") }
        enabledCipherSuites = (enabledCipherSuites.toList() + old).distinct().toTypedArray()
    }

    override fun getDefaultCipherSuites(): Array<String> = normal.defaultCipherSuites
    override fun getSupportedCipherSuites(): Array<String> = normal.supportedCipherSuites
    override fun createSocket() = normal.createSocket().allowOld()
    override fun createSocket(s: Socket, host: String, port: Int, autoClose: Boolean) =
        normal.createSocket(s, host, port, autoClose).allowOld()
    override fun createSocket(host: String, port: Int) = normal.createSocket(host, port).allowOld()
    override fun createSocket(host: String, port: Int, from: InetAddress, fromPort: Int) =
        normal.createSocket(host, port, from, fromPort).allowOld()
    override fun createSocket(host: InetAddress, port: Int) = normal.createSocket(host, port).allowOld()
    override fun createSocket(host: InetAddress, port: Int, from: InetAddress, fromPort: Int) =
        normal.createSocket(host, port, from, fromPort).allowOld()
}
