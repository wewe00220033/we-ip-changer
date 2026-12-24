package weip.app

import android.content.Context
import weip.Message
import weip.Text

/** Keeps an address or a name in one piece inside a right-to-left sentence. */
fun isolated(value: String) = "\u2068$value\u2069"

fun Context.words(message: Message): String =
    getString(id(message.text), *message.args.map(::isolated).toTypedArray())

/** Written out, so that a missing text stops the build and not the user. */
private fun id(text: Text) = when (text) {
    Text.CANCELLED -> R.string.cancelled
    Text.UNEXPECTED -> R.string.unexpected
    Text.NO_WIFI -> R.string.no_wifi
    Text.PASSWORD_EMPTY -> R.string.password_empty
    Text.HOST_NOT_LOCAL -> R.string.host_not_local
    Text.NOT_LINKED -> R.string.not_linked
    Text.SETUP_DONE -> R.string.setup_done
    Text.SAVE_FAILED -> R.string.save_failed
    Text.SAVED_UNREADABLE -> R.string.saved_unreadable
    Text.SAVED_WRONG -> R.string.saved_wrong
    Text.LOGIN_WRONG -> R.string.login_wrong
    Text.LOGIN_LOCKED -> R.string.login_locked
    Text.LOGIN_DUPLICATE -> R.string.login_duplicate
    Text.LOGIN_CROWDED -> R.string.login_crowded
    Text.LOGIN_UNEXPECTED -> R.string.login_unexpected
    Text.SESSION_EXPIRED -> R.string.session_expired
    Text.SESSION_RENEWED -> R.string.session_renewed
    Text.LOGOUT_UNCONFIRMED -> R.string.logout_unconfirmed
    Text.ROUTER_UNREACHABLE -> R.string.router_unreachable
    Text.ROUTER_HTTP_ERROR -> R.string.router_http_error
    Text.ROUTER_UNSUPPORTED -> R.string.router_unsupported
    Text.ROUTER_DENIED -> R.string.router_denied
    Text.ROUTER_REFUSED -> R.string.router_refused
    Text.REPLY_UNREADABLE -> R.string.reply_unreadable
    Text.CERTIFICATE_CHANGED -> R.string.certificate_changed
    Text.REBOOTING -> R.string.rebooting
    Text.WAN_EMPTY -> R.string.wan_empty
    Text.WAN_NONE -> R.string.wan_none
    Text.WAN_SEVERAL -> R.string.wan_several
    Text.ACTIVE_CONNECTION -> R.string.active_connection
    Text.CONNECTION -> R.string.connection
    Text.CONNECTIONS_HIDDEN -> R.string.connections_hidden
    Text.KIND_PUBLIC -> R.string.kind_public
    Text.KIND_CGNAT -> R.string.kind_cgnat
    Text.KIND_PRIVATE -> R.string.kind_private
    Text.CHECKING_IP -> R.string.checking_ip
    Text.IP_NOW -> R.string.ip_now
    Text.IP_SAME -> R.string.ip_same
    Text.IP_UNCONFIRMED -> R.string.ip_unconfirmed
    Text.IP_UNKNOWN_BEFORE -> R.string.ip_unknown_before
    Text.WARP_ON -> R.string.warp_on
    Text.ATTEMPT -> R.string.attempt
    Text.NO_REPLY_CHECKING -> R.string.no_reply_checking
    Text.DROPPED -> R.string.dropped
    Text.DROP_NOT_SEEN -> R.string.drop_not_seen
    Text.BACK_ONLINE -> R.string.back_online
    Text.DID_NOT_COME_BACK -> R.string.did_not_come_back
    Text.UPDATE_CHECKING -> R.string.update_checking
    Text.UPDATE_NONE -> R.string.update_none
    Text.UPDATE_DOWNLOADING -> R.string.update_downloading
    Text.UPDATE_CONFIRM -> R.string.update_confirm
    Text.UPDATE_UNREACHABLE -> R.string.update_unreachable
    Text.UPDATE_DAMAGED -> R.string.update_damaged
    Text.UPDATE_REFUSED -> R.string.update_refused
    Text.UPDATE_FAILED -> R.string.update_failed
    Text.RESULT_CHANGED -> R.string.result_changed
    Text.RESULT_SAME -> R.string.result_same
    Text.RESULT_CGNAT -> R.string.result_cgnat
    Text.RESULT_UNCONFIRMED -> R.string.result_unconfirmed
}
