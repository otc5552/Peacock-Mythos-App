package io.github.peacockmythos.sync

import android.content.Context
import io.github.peacockmythos.hub.Device
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.BufferedReader
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.HttpURLConnection
import java.net.URL

/**
 * The laptop on the same WiFi, when the internet is off.
 *
 * Tailscale reaches the computer from anywhere, but it needs the uplink. On the same
 * network the computer announces itself on [DISCOVERY_PORT] and answers a turn on its
 * own port, guarded by a token per computer. This is the fallback the remote task tries
 * when the hub call fails, so a dead uplink reads as a slower answer, not as "offline".
 */
object LanLink {
    private const val SERVICE = "peacock-mythos"
    private const val DISCOVERY_PORT = 8790
    private const val PREFS = "peacock_lan"
    private const val KEY_PREFIX = "token:"

    data class Peer(val name: String, val host: String, val port: Int, val fingerprint: String)

    /** One announcement, or null when it is not a computer of ours. */
    fun parse(payload: String, host: String): Peer? {
        return try {
            val body = JSONObject(payload)
            if (body.optString("service") != SERVICE) return null
            val port = body.optInt("port", 0)
            if (port <= 0) return null
            Peer(
                name = body.optString("name", "computer"),
                host = host,
                port = port,
                fingerprint = body.optString("fingerprint"),
            )
        } catch (e: Exception) {
            null
        }
    }

    /** Listen for a few announcements and return the first computer that spoke. */
    suspend fun find(timeoutMs: Long = 1500): Peer? = withContext(Dispatchers.IO) {
        try {
            DatagramSocket(DISCOVERY_PORT).use { socket ->
                socket.soTimeout = 500
                val buffer = ByteArray(4096)
                val deadline = System.currentTimeMillis() + timeoutMs
                while (System.currentTimeMillis() < deadline) {
                    val packet = DatagramPacket(buffer, buffer.size)
                    try {
                        socket.receive(packet)
                    } catch (e: Exception) {
                        continue
                    }
                    val host = packet.address?.hostAddress ?: continue
                    val peer = parse(String(packet.data, 0, packet.length), host)
                    if (peer != null) return@withContext peer
                }
            }
            null
        } catch (e: Exception) {
            null
        }
    }

    fun token(context: Context, deviceId: String): String =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString(KEY_PREFIX + deviceId, "") ?: ""

    /** Store the token the computer printed when the LAN endpoint was switched on. */
    fun setToken(context: Context, deviceId: String, token: String) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString(KEY_PREFIX + deviceId, token).apply()
    }

    /** Send one turn to the computer directly. */
    suspend fun turn(
        context: Context,
        device: Device,
        text: String,
        onEvent: suspend (JSONObject) -> Unit,
    ): JSONObject = withContext(Dispatchers.IO) {
        val peer = find() ?: throw IllegalStateException("no computer answered on this WiFi")
        val token = token(context, device.id)
        if (token.isBlank()) throw IllegalStateException("no local token is saved for ${device.name}")
        onEvent(JSONObject().put("stage", "status").put("text", "using the local network"))
        val body = JSONObject().put("text", text).toString()
        val connection = URL("http://${peer.host}:${peer.port}/turn").openConnection() as HttpURLConnection
        try {
            connection.requestMethod = "POST"
            connection.connectTimeout = 5_000
            connection.readTimeout = 300_000
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/json")
            connection.setRequestProperty("Authorization", "Bearer $token")
            connection.outputStream.use { it.write(body.toByteArray()) }
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val payload = stream?.bufferedReader()?.use(BufferedReader::readText).orEmpty()
            if (code !in 200..299) throw IllegalStateException("the computer answered $code")
            JSONObject(payload)
        } finally {
            connection.disconnect()
        }
    }
}
