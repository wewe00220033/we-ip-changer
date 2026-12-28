package weip

import java.time.LocalDateTime

/** Waiting that can be cancelled, and replaced by fake time in tests. */
open class Pace {
    private val lock = Object()
    private var cancelled = false

    /** Seconds from any fixed moment. */
    open fun now(): Double = System.nanoTime() / 1e9

    /** The time on the phone's own clock. */
    open fun clock(): LocalDateTime = LocalDateTime.now()

    /** The same in seconds since 1970, which no change of the clocks can disturb. */
    open fun moment(): Long = System.currentTimeMillis() / 1000

    open fun sleep(seconds: Int) {
        val end = now() + seconds
        synchronized(lock) {
            while (!cancelled) {
                val left = ((end - now()) * 1000).toLong()
                if (left <= 0) return
                lock.wait(left)
            }
        }
        throw Cancelled()
    }

    /** For the moment before something that cannot be taken back. */
    fun stopIfCancelled() = sleep(0)

    fun cancel() = synchronized(lock) {
        cancelled = true
        lock.notifyAll()
    }
}
