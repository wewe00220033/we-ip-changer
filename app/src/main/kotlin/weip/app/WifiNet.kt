package weip.app

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import weip.AppError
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

    override fun open(url: URL) =
        (network ?: throw IOException("no Wi-Fi")).openConnection(url) as HttpURLConnection

    override fun close() = manager.unregisterNetworkCallback(callback)
}
