package com.openminis.app.laptop

import org.json.JSONArray

/**
 * What a laptop turn looks like on the phone.
 *
 * The runtime answers `GET /chat/{id}/events` with its timeline; this turns that timeline into the
 * few things the chat renders: the reply, the tool activity that produced it, and any notice. It
 * is deliberately tolerant of event shapes it does not know - a new event type must never break
 * the chat or silently swallow the reply - and it never invents text.
 */
object LaptopTurn {

    sealed interface Item {
        /** The model's reply, as the runtime recorded it. */
        data class Reply(val text: String) : Item

        /** One tool call the runtime made: what it was and what it was doing. */
        data class Tool(val name: String, val step: String) : Item

        /** A notice the runtime wanted the person to see. */
        data class Notice(val text: String) : Item
    }

    fun render(events: JSONArray?): List<Item> {
        if (events == null) return emptyList()
        val items = mutableListOf<Item>()
        for (index in 0 until events.length()) {
            val event = events.optJSONObject(index) ?: continue
            when (val type = event.optString("type")) {
                "assistant" -> {
                    val text = event.optString("text").trim()
                    if (text.isNotEmpty()) items += Item.Reply(text)
                }
                "notice" -> {
                    val text = event.optString("text").trim()
                    if (text.isNotEmpty()) items += Item.Notice(text)
                }
                // The user's own line is already in the chat: the app appended it before sending.
                "user" -> Unit
                else -> {
                    val name = event.optString("tool").ifBlank { event.optString("name") }
                    if (name.isNotBlank()) {
                        val step = event.optString("step").ifBlank {
                            event.optString("text").ifBlank { event.optString("summary") }
                        }
                        items += Item.Tool(name, step)
                    } else if (type.isNotBlank() && type != "tool") {
                        // An event shape this build does not know: keep it visible rather than
                        // dropping it, but do not pretend to understand it.
                        val text = event.optString("text").trim()
                        if (text.isNotEmpty()) items += Item.Notice(text)
                    }
                }
            }
        }
        return items
    }

    /** The reply text alone, which is what the chat bubble shows. */
    fun reply(events: JSONArray?): String =
        render(events).filterIsInstance<Item.Reply>().joinToString("\n\n") { it.text }
}
