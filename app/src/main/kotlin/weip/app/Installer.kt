package weip.app

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInfo
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.os.Build
import java.io.File
import java.io.IOException
import weip.AppError
import weip.Message
import weip.Text
import weip.sha256

/** Hands a downloaded update to Android, which asks the user and installs it over this copy, so
 * the saved login stays. Only an app signed with the project's permanent key gets that far. */
class Installer(
    private val context: Context,
    private val signer: String = BuildConfig.SIGNER,
    private val installed: Int = BuildConfig.VERSION_CODE,
) {
    @Suppress("DEPRECATION") // the newer way does not work for files on older systems
    fun check(apk: File) {
        val info = context.packageManager.getPackageArchiveInfo(apk.path, PackageManager.GET_SIGNATURES)
        val good = info != null && info.packageName == context.packageName && signerOf(info) == signer &&
            info.versionCode > installed
        if (!good) throw AppError(Text.UPDATE_REFUSED)
    }

    fun install(apk: File) {
        val installer = context.packageManager.packageInstaller
        try {
            installer.mySessions.forEach { installer.abandonSession(it.sessionId) } // left from an earlier try
            val wanted = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
            wanted.setAppPackageName(context.packageName)
            val id = installer.createSession(wanted)
            installer.openSession(id).use { session ->
                session.openWrite("app", 0, apk.length()).use { out ->
                    apk.inputStream().use { it.copyTo(out) }
                    session.fsync(out)
                }
                // Android adds its answer to this intent, so it must be a changeable one.
                val changeable = if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
                val answer = PendingIntent.getBroadcast(
                    context, 0, Intent(context, InstallAnswer::class.java),
                    PendingIntent.FLAG_UPDATE_CURRENT or changeable,
                )
                session.commit(answer.intentSender)
            }
        } catch (e: IOException) {
            throw AppError(Text.UPDATE_FAILED, e.message ?: e.javaClass.simpleName)
        }
    }

    companion object {
        /** The fingerprint of the one key an app was signed with. */
        @Suppress("DEPRECATION")
        fun signerOf(info: PackageInfo) = info.signatures?.singleOrNull()?.let { sha256(it.toByteArray()) }
    }
}

/** What Android says about the installation. */
class InstallAnswer : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        when (val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                @Suppress("DEPRECATION")
                val question = intent.getParcelableExtra<Intent>(Intent.EXTRA_INTENT) ?: return
                context.startActivity(question.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            }
            PackageInstaller.STATUS_SUCCESS -> Unit
            PackageInstaller.STATUS_FAILURE_ABORTED -> Work.show(Result(Message(Text.CANCELLED), Tone.WARN))
            else -> {
                val reason = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: "$status"
                Work.show(Result(Message(Text.UPDATE_FAILED, reason), Tone.BAD))
            }
        }
    }
}
