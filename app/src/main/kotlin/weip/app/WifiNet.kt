package weip.app

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.net.TrafficStats
import android.os.Build
import java.io.IOException
import java.net.DatagramSocket
import java.net.HttpURLConnection
import java.net.Inet4Address
import java.net.Socket
import java.net.URL
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import weip.AppError
import weip.Moved
import weip.Net
import weip.Text

/** Every connection goes through Wi-Fi, also while it has no internet. Otherwise the phone would
 * move to mobile data in the middle, and its address there would look like a new one. */
class WifiNet(context: Context) : Net, AutoCloseable {
    private val manager = context.getSystemService(ConnectivityManager::class.java)
    private val ready = CountDownLatch(1)

    @Volatile private var network: Network? = null

    private val callback = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(found: Network) {
            network = found
            ready.countDown()
        }

        override fun onLost(lost: Network) {
            if (network == lost) network = null
        }
    }

    init {
        val wifi = NetworkRequest.Builder().addTransportType(NetworkCapabilities.TRANSPORT_WIFI).build()
        manager.requestNetwork(wifi, callback)
        if (!ready.await(5, TimeUnit.SECONDS)) {
            close()
            throw AppError(Text.NO_WIFI)
        }
    }

    /** This phone's own address at home. */
    val address get() = network?.let(manager::getLinkProperties)?.linkAddresses.orEmpty()
        .map { it.address }.filterIsInstance<Inet4Address>().firstOrNull()?.hostAddress

    /** Where the network says that the router is. */
    val gateway get() = network?.let(manager::getLinkProperties)?.routes.orEmpty()
        .filter { it.isDefaultRoute }.mapNotNull { it.gateway }.filterIsInstance<Inet4Address>()
        .firstOrNull { !it.isAnyLocalAddress }?.hostAddress

    /** What this phone has moved over the Wi-Fi. Older versions of Android only tell it for all
     * networks together, which would count the traffic of a VPN twice. */
    val moved: Moved? get() {
        if (Build.VERSION.SDK_INT < 31) return null
        val card = network?.let(manager::getLinkProperties)?.interfaceName ?: return null
        val (down, up) = TrafficStats.getRxBytes(card) to TrafficStats.getTxBytes(card)
        return if (down < 0 || up < 0) null else Moved(down, up)
    }

    override fun open(url: URL) =
        (network ?: throw IOException("no Wi-Fi")).openConnection(url) as HttpURLConnection

    override fun datagram() = DatagramSocket().also { (network ?: throw IOException("no Wi-Fi")).bindSocket(it) }

    override fun socket(): Socket = (network ?: throw IOException("no Wi-Fi")).socketFactory.createSocket()

    override fun close() = manager.unregisterNetworkCallback(callback)
}
