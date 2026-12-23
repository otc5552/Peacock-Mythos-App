package io.github.peacockmythos.sync

import io.github.peacockmythos.hub.Device
import io.github.peacockmythos.hub.HubException
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

class RemoteDeviceTask(private val device: Device, private val text: String, private val language: String, val callId: String) {
    suspend fun run(
        call: suspend (String, String, String, JSONObject, (JSONObject) -> Unit) -> JSONObject,
        onEvent: suspend (JSONObject) -> Unit,
        stop: suspend (String) -> Unit,
        lan: (suspend (String, suspend (JSONObject) -> Unit) -> JSONObject)? = null,
    ): JSONObject {
        if (!device.online) throw HubException("device_offline", "the destination is offline")
        if ("task" !in device.actions) throw HubException("unknown_action", "the destination does not accept tasks")
        try {
            return coroutineScope {
                val events = Channel<JSONObject>(Channel.UNLIMITED)
                val consumer = launch { for (event in events) onEvent(event) }
                try {
                    val result = call(callId, device.id, "task", JSONObject()
                        .put("text", text).put("language", language).put("stream", true)) { events.trySend(it) }
                    events.close()
                    consumer.join()
                    result
                } finally {
                    events.close()
                    consumer.cancel()
                }
            }
        } catch (e: Exception) {
            // The relay needs the internet. On the same WiFi the computer answers
            // directly, so a dead uplink is a slower answer rather than "offline".
            if (lan != null) {
                try {
                    return lan(text, onEvent)
                } catch (local: Exception) {
                    // fall through to the relay's own error: it says more about why
                }
            }
            withContext(NonCancellable) { runCatching { stop(callId) } }
            throw e
        }
    }
}
