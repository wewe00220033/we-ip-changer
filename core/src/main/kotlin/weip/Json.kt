package weip

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import org.json.JSONTokener

/** Written here because Android's own writer turns "/" into "\/", which the router's simple
 * reader may not understand. Letters stay letters: it would keep an escaped one as "u0627". */
fun toJson(value: Any): String = when (value) {
    is Map<*, *> -> value.entries.joinToString(",", "{", "}") { "${toJson(it.key!!)}:${toJson(it.value!!)}" }
    is Iterable<*> -> value.joinToString(",", "[", "]") { toJson(it!!) }
    is Number, is Boolean, JSONObject.NULL -> value.toString()
    else -> value.toString().map { c ->
        when {
            c == '"' || c == '\\' -> "\\$c"
            c < ' ' || c == '\u007F' -> "\\u" + hex(c.code, 4)
            else -> c.toString()
        }
    }.joinToString("", "\"", "\"")
}

/** Decode a reply, removing the guard `while(1);` and the comment signs around it. */
fun unwrapJson(body: String): Any {
    var text = body.trim()
    if (text.startsWith("while(1);")) text = text.substringAfter("/*").substringBeforeLast("*/")
    val value = try {
        JSONTokener(text).nextValue()
    } catch (e: JSONException) {
        null
    }
    return value.takeIf { it is JSONObject || it is JSONArray } ?: throw AppError(Text.REPLY_UNREADABLE)
}

/** Everything in it, so that it can be sent back as it came. */
fun JSONObject.plain(): Map<String, Any> = keys().asSequence().associateWith { plain(get(it)) }

private fun plain(value: Any): Any = when (value) {
    is JSONObject -> value.plain()
    is JSONArray -> (0 until value.length()).map { plain(value.get(it)) }
    else -> value
}

fun JSONObject.text(key: String): String = if (isNull(key)) "" else get(key).toString()
