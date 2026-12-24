package weip.app

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import java.io.File
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import org.json.JSONObject
import weip.AppError
import weip.Login
import weip.Logins
import weip.ROUTERS
import weip.Text
import weip.text
import weip.toJson

/** The router login, encrypted with a key that Android Keystore never hands out, not even to
 * this app. If encrypting fails, nothing is saved: there is no unencrypted way. */
class Vault(context: Context) : Logins {
    private val file = File(context.filesDir, "login.bin")
    private val store = KeyStore.getInstance(STORE).apply { load(null) }

    val linked get() = file.exists()

    override fun load(): Login? {
        if (!linked) return null
        try {
            val data = AtomicFile(file).readFully()
            val cipher = Cipher.getInstance(CIPHER)
            cipher.init(Cipher.DECRYPT_MODE, store.getKey(ALIAS, null), GCMParameterSpec(128, data, 0, IV_SIZE))
            val saved = JSONObject(String(cipher.doFinal(data, IV_SIZE, data.size - IV_SIZE)))
            return Login(
                saved.getString("host"), saved.getString("user"), saved.getString("password"),
                saved.text("fingerprint").ifEmpty { throw IllegalStateException("no fingerprint") },
                saved.text("model").ifEmpty { ROUTERS.first().id }, // 0.1.1 and older knew only one
            )
        } catch (e: Exception) {
            throw AppError(Text.SAVED_UNREADABLE)
        }
    }

    override fun save(login: Login) {
        try {
            val cipher = Cipher.getInstance(CIPHER)
            cipher.init(Cipher.ENCRYPT_MODE, newKey())
            check(cipher.iv.size == IV_SIZE)
            val text = toJson(
                mapOf(
                    "host" to login.host, "user" to login.user, "password" to login.password,
                    "fingerprint" to login.fingerprint!!, "model" to login.model,
                ),
            )
            val data = cipher.iv + cipher.doFinal(text.toByteArray())
            AtomicFile(file).run { startWrite().let { it.write(data); finishWrite(it) } }
        } catch (e: Exception) {
            forget()
            throw AppError(Text.SAVE_FAILED)
        }
    }

    override fun forget() {
        AtomicFile(file).delete()
        store.deleteEntry(ALIAS)
    }

    /** Replaces the old one, so an old copy of the file cannot be read any more. */
    private fun newKey(): SecretKey = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, STORE).run {
        init(
            KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build(),
        )
        generateKey()
    }

    private companion object {
        const val STORE = "AndroidKeyStore"
        const val ALIAS = "router-login"
        const val CIPHER = "AES/GCM/NoPadding"
        const val IV_SIZE = 12
    }
}
