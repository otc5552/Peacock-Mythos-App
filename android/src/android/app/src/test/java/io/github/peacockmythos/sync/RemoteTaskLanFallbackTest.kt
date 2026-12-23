package io.github.peacockmythos.sync

import io.github.peacockmythos.hub.Device
import io.github.peacockmythos.hub.HubException
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class RemoteTaskLanFallbackTest {
    private val device = Device(
        id = "desk", name = "Desk", kind = "computer", os = "windows", version = "1.0.11",
        online = true, actions = listOf("task"), lastSeen = 0L,
    )

    @Test fun `a failed relay call falls back to the local network`() = runBlocking {
        val events = mutableListOf<JSONObject>()
        val result = RemoteDeviceTask(device, "hello", "en", "call-1").run(
            call = { _, _, _, _, _ -> throw HubException("timeout", "the relay did not answer") },
            onEvent = { events += it },
            stop = { },
            lan = { text, event ->
                event(JSONObject().put("stage", "text").put("text", "local answer"))
                JSONObject().put("text", "local answer for $text")
            },
        )
        assertEquals("local answer for hello", RemoteTaskReply.answer(result))
        assertTrue(events.any { it.optString("text") == "local answer" })
    }

    @Test fun `when the local network also fails the relay's error is the one reported`() = runBlocking {
        val error = try {
            RemoteDeviceTask(device, "hello", "en", "call-2").run(
                call = { _, _, _, _, _ -> throw HubException("timeout", "the relay did not answer") },
                onEvent = { },
                stop = { },
                lan = { _, _ -> throw IllegalStateException("no computer answered on this WiFi") },
            )
            null
        } catch (e: Exception) {
            e
        }
        assertTrue(error is HubException)
        assertEquals("timeout", (error as HubException).code)
    }

    @Test fun `without a local path the relay error is unchanged`() = runBlocking {
        val error = try {
            RemoteDeviceTask(device, "hello", "en", "call-3").run(
                call = { _, _, _, _, _ -> throw HubException("device_offline", "gone") },
                onEvent = { },
                stop = { },
            )
            null
        } catch (e: Exception) {
            e
        }
        assertTrue(error is HubException)
    }
}
