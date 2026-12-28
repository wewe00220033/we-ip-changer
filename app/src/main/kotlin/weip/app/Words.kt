package weip.app

import android.content.Context
import android.view.View
import java.time.Instant
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneId
import java.util.Locale
import weip.Daily
import weip.Event
import weip.Message
import weip.Plan
import weip.PlanKind
import weip.PlanNews
import weip.Round
import weip.Text
import weip.Try
import weip.clockText
import weip.lastingText

/** Keeps an address or a name in one piece inside a right-to-left sentence. */
fun isolated(value: String) = "\u2068$value\u2069"

fun Context.words(message: Message): String =
    getString(id(message.text), *message.args.map(::isolated).toTypedArray())

/** A time as people say it: "today 21:30". */
fun Context.moment(at: LocalDateTime, today: LocalDate = LocalDate.now()): String {
    val time = isolated(String.format(Locale.ROOT, "%02d:%02d", at.hour, at.minute))
    return when (at.toLocalDate()) {
        today -> getString(R.string.today, time)
        today.plusDays(1) -> getString(R.string.tomorrow, time)
        else -> isolated(String.format(Locale.ROOT, "%02d/%02d", at.dayOfMonth, at.monthValue)) + " " + time
    }
}

/** The same for seconds since 1970. */
fun Context.moment(seconds: Long) = moment(LocalDateTime.ofInstant(Instant.ofEpochSecond(seconds), ZoneId.systemDefault()))

/** How a planned cut went. */
fun Context.words(news: PlanNews): String {
    val problem = news.problem
    return when {
        problem != null -> words(Message(news.text, words(problem)))
        news.names.isEmpty() -> words(Message(news.text))
        else -> words(Message(news.text, moment(news.until), news.names.joinToString(getString(R.string.comma))))
    }
}

/** A plan as a sentence. */
fun Context.describe(plan: Plan): String {
    fun length(minutes: Int) = if (minutes < 60 || minutes % 60 == 0 && minutes < 24 * 60) spanText(minutes * 60L) else lastingText(minutes * 60L)
    fun list(all: List<String>) = all.joinToString(getString(R.string.comma))
    return when (plan.kind) {
        PlanKind.ONCE -> getString(R.string.plan_once, moment(plan.at), moment(plan.at + plan.length * 60L))
        PlanKind.HOURS -> {
            val times = list(plan.periods.sortedBy { it.first }.map { (start, end) -> getString(R.string.daily_times, isolated(clockText(start)), isolated(clockText(end))) })
            val days = resources.getStringArray(R.array.days)
            if (plan.days.all { it }) {
                getString(R.string.plan_hours, times)
            } else {
                getString(R.string.plan_hours_some, times, list(weekOrder().filter { plan.days[it] }.map { days[it] }))
            }
        }
        PlanKind.REPEAT -> {
            val words = when (plan.per) {
                Round.HOUR -> if (plan.again) R.string.plan_repeat_hour else R.string.plan_repeat_hour_once
                Round.DAY -> if (plan.again) R.string.plan_repeat_day else R.string.plan_repeat_day_once
            }
            getString(words, isolated("${plan.times}"), length(plan.length)) + " " +
                getString(if (plan.random) R.string.plan_random else R.string.plan_regular, length(plan.gap))
        }
    }
}

/** The attempts of one run, such as "Attempts: 2, results: same address, changed". */
fun Context.tries(event: Event) = getString(R.string.history_tries, "${event.tries.size}", event.tries.joinToString(getString(R.string.comma)) {
    getString(
        when (it) {
            Try.CHANGED -> R.string.try_changed
            Try.SAME -> R.string.try_same
            Try.CGNAT -> R.string.try_cgnat
            Try.UNCONFIRMED -> R.string.try_unconfirmed
            Try.FAILED -> R.string.try_failed
        },
    )
})

/** The hours as a sentence. */
fun Context.hours(daily: Daily): String {
    val (start, end) = listOf(daily.start, daily.end).map { isolated(clockText(it)) }
    if (daily.everyDay) return getString(R.string.daily_every, start, end)
    val days = resources.getStringArray(R.array.days)
    return getString(R.string.daily_some, start, end, weekOrder().filter { daily.days[it] }.joinToString(getString(R.string.comma)) { days[it] })
}

/** The days as a calendar in this language shows them; 0 is Monday. */
fun Context.weekOrder() = if (resources.configuration.layoutDirection == View.LAYOUT_DIRECTION_RTL) List(7) { (it + 5) % 7 } else List(7) { it }

/** That the Wi-Fi is open to everybody, for as long as it is. */
fun Context.wifiIsOpen(until: LocalDateTime?) = when {
    until == null -> getString(R.string.wifi_is_open)
    until.isAfter(LocalDateTime.now()) -> getString(R.string.wifi_is_open_until, moment(until))
    else -> getString(R.string.wifi_is_open_late)
}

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
    Text.COOLING_DOWN -> R.string.cooling_down
    Text.BRINGING_BACK -> R.string.bringing_back
    Text.REBOOT_DONE -> R.string.reboot_done
    Text.REBOOT_UNSEEN -> R.string.reboot_unseen
    Text.REBOOT_NOT_BACK -> R.string.reboot_not_back
    Text.HEALTH_GOOD -> R.string.health_good
    Text.HEALTH_UNSURE -> R.string.health_unsure
    Text.HEALTH_NO_ROUTER -> R.string.health_no_router
    Text.HEALTH_NO_INTERNET -> R.string.health_no_internet
    Text.HEALTH_CUT -> R.string.health_cut
    Text.HEALTH_NOTHING -> R.string.health_nothing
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
    Text.BOOK_DAMAGED -> R.string.book_damaged
    Text.HANDOVER_DAMAGED -> R.string.handover_damaged
    Text.DEVICES_COUNT -> R.string.devices_count
    Text.DEVICE_GONE -> R.string.device_gone
    Text.DEVICE_GUARDED -> R.string.device_guarded
    Text.DEVICE_OTHER_RULE -> R.string.device_other_rule
    Text.OWN_DEVICE_UNKNOWN -> R.string.own_device_unknown
    Text.NOBODY_TO_CUT -> R.string.nobody_to_cut
    Text.MAC_WRONG -> R.string.mac_wrong
    Text.IP_UNKNOWN -> R.string.ip_unknown
    Text.NAME_MISSING -> R.string.name_missing
    Text.GUEST_GUARDED -> R.string.guest_guarded
    Text.FORGET_NOT_NOW -> R.string.forget_not_now
    Text.ROUTER_CLOCK_WRONG -> R.string.router_clock_wrong
    Text.RULES_FULL -> R.string.rules_full
    Text.CUT_LENGTH -> R.string.cut_length
    Text.CUT_LENGTH_LONG -> R.string.cut_length_long
    Text.CUT_UNCONFIRMED -> R.string.cut_unconfirmed
    Text.RESTORE_UNCONFIRMED -> R.string.restore_unconfirmed
    Text.WIFI_OPEN -> R.string.wifi_open
    Text.WIFI_GUARDED -> R.string.wifi_guarded
    Text.WIFI_FULL -> R.string.wifi_full
    Text.WIFI_LAST -> R.string.wifi_last
    Text.WIFI_UNCONFIRMED -> R.string.wifi_unconfirmed
    Text.WIFI_NO_LIST -> R.string.wifi_no_list
    Text.WIFI_LOCKOUT -> R.string.wifi_lockout
    Text.PLANS_MANY -> R.string.plans_many
    Text.PERIODS_NONE -> R.string.periods_none
    Text.PERIODS_EMPTY -> R.string.periods_empty
    Text.PERIODS_OVERLAP -> R.string.periods_overlap
    Text.REPEAT_GAP_SHORT -> R.string.repeat_gap_short
    Text.REPEAT_FULL -> R.string.repeat_full
    Text.DAILY_NO_DAY -> R.string.daily_no_day
    Text.PLAN_CUT -> R.string.plan_cut
    Text.PLAN_MISSED -> R.string.plan_missed
    Text.PLAN_WAITS -> R.string.plan_waits
    Text.PLAN_PROBLEM -> R.string.plan_problem
    Text.PRAYER_NOBODY -> R.string.prayer_nobody
    Text.PRAYER_NOTHING -> R.string.prayer_nothing
    Text.PRAYER_LENGTH -> R.string.prayer_length
    Text.PRAYER_CUT -> R.string.prayer_cut
    Text.PRAYER_ASLEEP -> R.string.prayer_asleep
    Text.PRAYER_GUARDED -> R.string.prayer_guarded
    Text.PRAYER_FREED -> R.string.prayer_freed
    Text.PRAYER_PROBLEM -> R.string.prayer_problem
    Text.PRAYER_SAVED -> R.string.prayer_saved
    Text.PRAYER_STILL_HOURS -> R.string.prayer_still_hours
    Text.COMPUTER_SILENT -> R.string.computer_silent
    Text.COMPUTER_KEY -> R.string.computer_key
    Text.DONE_PLAN -> R.string.done_plan
    Text.DONE_PLAN_STOPPED -> R.string.done_plan_stopped
    Text.DONE_PLAN_STOPPED_BOTH -> R.string.done_plan_stopped_both
    Text.DAILY_MIDNIGHT -> R.string.daily_midnight
    Text.DAILY_CLOCK -> R.string.daily_clock
    Text.DAILY_GUEST -> R.string.daily_guest
    Text.GUEST_DAILY -> R.string.guest_daily
    Text.DONE_DAILY -> R.string.done_daily
    Text.DONE_DAILY_OFF -> R.string.done_daily_off
    Text.GUEST_WIFI_NONE -> R.string.guest_wifi_none
    Text.GUEST_WIFI_OPEN -> R.string.guest_wifi_open
    Text.GUEST_WIFI_WEAK -> R.string.guest_wifi_weak
    Text.GUEST_WIFI_UNCONFIRMED -> R.string.guest_wifi_unconfirmed
    Text.DONE_GUEST_WIFI_ON -> R.string.done_guest_wifi_on
    Text.DONE_GUEST_WIFI_OFF -> R.string.done_guest_wifi_off
    Text.DNS_SILENT -> R.string.dns_silent
    Text.DNS_UNUSED -> R.string.dns_unused
    Text.DNS_UNCONFIRMED -> R.string.dns_unconfirmed
    Text.DONE_DNS -> R.string.done_dns
    Text.DONE_DNS_BEFORE -> R.string.done_dns_before
    Text.DONE_CUT -> R.string.done_cut
    Text.DONE_RESTORED -> R.string.done_restored
    Text.DONE_GUEST -> R.string.done_guest
    Text.DONE_WIFI_ON -> R.string.done_wifi_on
    Text.DONE_WIFI_OFF -> R.string.done_wifi_off
    Text.DONE_WIFI_OPEN -> R.string.done_wifi_open
    Text.DONE_WIFI_ONLY -> R.string.done_wifi_only
    Text.DONE_CUT_OTHERS -> R.string.done_cut_others
    Text.DONE_CUT_ALL -> R.string.done_cut_all
    Text.DONE_RESTORED_HOME -> R.string.done_restored_home
    Text.DONE_RESTORED_ALL -> R.string.done_restored_all
}
