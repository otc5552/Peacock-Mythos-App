package com.openminis.app.laptop

import android.content.Context
import android.content.SharedPreferences
import android.net.Uri
import com.openminis.app.util.EncryptedPrefsFactory
import org.json.JSONObject
import java.io.BufferedReader
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLDecoder
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * The laptop the phone is paired with: what the desktop app's bridge printed
 * as a QR code, stored in the same encrypted preferences the app already uses
 * for secrets.
 *
 * The pairing URI is `peacock-mythos://laptop?host=…&port=…&token=…&name=…`,
 * which is what `pairingUri()` in harness/desktop/src/bridge-server.ts builds.
 */
/**
 * The laptop's current public address, published by the machine itself.
 *
 * A quick tunnel gets a new address every time it starts, so the phone cannot
 * store one. The laptop writes its current address to a file in its own public
 * repository, and this reads it: a changing address stops being something the
 * owner has to type.
 */
object TunnelAddress {
    // The laptop publishes its current tunnel address to a public ntfy topic:
    // a plain GET to read, no account, and the app needs nothing but the topic
    // name. The address itself is still gated by the pairing token.
    private const val URL_FILE =
        "https://ntfy.sh/peacock-tunnel-9f3c1a7b2e5d4c60/raw?poll=1&since=all"
    private const val TTL_MS = 5 * 60 * 1000L

    @Volatile private var value: String? = null
    @Volatile private var fetchedAt: Long = 0L

    fun cached(): String? = value

    suspend fun refresh(force: Boolean = false) = withContext(Dispatchers.IO) {
        if (!force && value != null && System.currentTimeMillis() - fetchedAt < TTL_MS) return@withContext
        runCatching {
            val connection = (URL(URL_FILE).openConnection() as HttpURLConnection).apply {
                connectTimeout = 5_000
                readTimeout = 8_000
                setRequestProperty("Accept", "text/plain")
                setRequestProperty("User-Agent", "peacock-app")
            }
            if (connection.responseCode in 200..299) {
                // The topic is a log of published addresses, oldest first, so
                // the newest one is the last line that looks like an address.
                val text = connection.inputStream.bufferedReader().use { it.readText() }
                val newest = text.lineSequence()
                    .map { it.trim() }
                    .lastOrNull { it.startsWith("https://") && it.contains(".trycloudflare.com") }
                if (newest != null) {
                    value = newest.trimEnd('/')
                    fetchedAt = System.currentTimeMillis()
                }
            }
        }
    }
}

data class LaptopPairing(
    val host: String,
    val port: Int,
    val token: String,
    val name: String,
) {
    /**
     * The address to talk to. When the laptop publishes a tunnel address, that
     * one is preferred because it works on any network; the LAN address stays
     * as the fallback for when the tunnel is down.
     */
    val baseUrl: String get() = TunnelAddress.cached() ?: "http://$host:$port"
    val lanUrl: String get() = "http://$host:$port"
    val displayName: String get() = name.ifBlank { "$host:$port" }

    fun toJson(): JSONObject = JSONObject().apply {
        put("host", host)
        put("port", port)
        put("token", token)
        put("name", name)
    }

    companion object {
        fun fromJson(json: JSONObject): LaptopPairing = LaptopPairing(
            host = json.optString("host"),
            port = json.optInt("port"),
            token = json.optString("token"),
            name = json.optString("name"),
        )

        /** Null when the URI is not a laptop pairing, or is missing a field. */
        fun parse(uri: Uri): LaptopPairing? {
            if (uri.scheme != "peacock-mythos" && uri.scheme != "minis") return null
            if (uri.host != "laptop") return null
            val host = uri.getQueryParameter("host")?.takeIf { it.isNotBlank() } ?: return null
            val port = uri.getQueryParameter("port")?.toIntOrNull() ?: return null
            val token = uri.getQueryParameter("token")?.takeIf { it.length >= 16 } ?: return null
            val name = uri.getQueryParameter("name").orEmpty()
            return LaptopPairing(host, port, token, name)
        }

        /** For the "paste the link" fallback when the camera app will not open the app. */
        fun parse(text: String): LaptopPairing? =
            runCatching { parse(Uri.parse(URLDecoder.decode(text.trim(), "UTF-8"))) }.getOrNull()
    }
}

/** Where the paired laptop lives between launches. */
class LaptopBridgeStore(context: Context) {
    private val prefs: SharedPreferences by lazy {
        EncryptedPrefsFactory.safeCreate(context, PREFS_NAME)
    }

    fun current(): LaptopPairing? {
        val raw = prefs.getString(KEY_PAIRING, null) ?: return null
        return runCatching { LaptopPairing.fromJson(JSONObject(raw)) }.getOrNull()
            ?.takeIf { it.host.isNotBlank() && it.port > 0 && it.token.isNotBlank() }
    }

    fun save(pairing: LaptopPairing) {
        prefs.edit().putString(KEY_PAIRING, pairing.toJson().toString()).apply()
    }

    fun clear() {
        prefs.edit().remove(KEY_PAIRING).apply()
    }

    fun isPaired(): Boolean = current() != null

    private companion object {
        const val PREFS_NAME = "laptop_bridge"
        const val KEY_PAIRING = "pairing"
    }
}

/** What a bridge call came back with: the JSON body, or why there is none. */
sealed interface LaptopResult {
    data class Ok(val body: JSONObject) : LaptopResult
    /** [message] is written for the user, in Arabic, and is safe to show as-is. */
    data class Failed(val message: String) : LaptopResult
}

/**
 * Talks to the laptop bridge.
 *
 * Every failure carries the Arabic sentence the user should see, because the
 * point of this whole piece is that he never has to guess why something did
 * not work: the laptop being asleep, off the Wi-Fi, or paired with a token
 * that no longer matches are three different problems with three different
 * fixes, and they must not all arrive as "connection error".
 */
class LaptopClient(private val pairing: LaptopPairing) {

    suspend fun info(): LaptopResult = call("GET", "/info")

    suspend fun shell(command: String, cwd: String?, timeoutMs: Int): LaptopResult =
        call(
            "POST",
            "/shell",
            JSONObject().apply {
                put("command", command)
                if (!cwd.isNullOrBlank()) put("cwd", cwd)
                put("timeout_ms", timeoutMs)
            },
            readTimeoutMs = (timeoutMs + 15_000).toLong(),
        )

    suspend fun list(path: String): LaptopResult =
        call("GET", "/fs/list?path=${java.net.URLEncoder.encode(path, "UTF-8")}")

    suspend fun read(path: String, maxBytes: Int = 256 * 1024): LaptopResult =
        call("POST", "/fs/read", JSONObject().apply { put("path", path); put("max_bytes", maxBytes) })

    // The user's own accounts. The secret is posted once and never comes back: the answer is
    // presence, a masked label and whether a real read worked.
    suspend fun accounts(): LaptopResult = call("GET", "/accounts", readTimeoutMs = 30_000)

    suspend fun saveAccount(name: String, values: Map<String, String>): LaptopResult =
        call(
            "POST",
            "/accounts/$name/secrets",
            JSONObject().apply { values.forEach { (k, v) -> put(k, v) } },
            readTimeoutMs = 30_000,
        )

    suspend fun testAccount(name: String): LaptopResult =
        call("POST", "/accounts/$name/test", JSONObject(), readTimeoutMs = 60_000)

    // One tap: GitHub's device flow. The code comes back to be shown, the token never does.
    suspend fun githubDeviceStart(): LaptopResult =
        call("POST", "/accounts/github/device", JSONObject(), readTimeoutMs = 30_000)

    suspend fun githubDevicePoll(deviceCode: String): LaptopResult =
        call(
            "POST",
            "/accounts/github/device/poll",
            JSONObject().apply { put("device_code", deviceCode) },
            readTimeoutMs = 30_000,
        )

    suspend fun saveGithubClientId(clientId: String): LaptopResult =
        call(
            "POST",
            "/accounts/github/client-id",
            JSONObject().apply { put("client_id", clientId) },
            readTimeoutMs = 20_000,
        )

    suspend fun forgetAccount(name: String): LaptopResult =
        call("DELETE", "/accounts/$name", readTimeoutMs = 30_000)

    // The phone's chat, answered by the laptop's runtime: the turn runs where the tools are.
    // `POST /chat` starts or continues a thread; `GET /chat/{id}/events` reads its timeline.
    suspend fun chat(text: String, threadId: String?): LaptopResult =
        call(
            "POST",
            "/chat",
            JSONObject().apply {
                put("text", text)
                if (!threadId.isNullOrBlank()) put("thread_id", threadId)
            },
            readTimeoutMs = 120_000,
        )

    suspend fun chatEvents(threadId: String): LaptopResult =
        call(
            "GET",
            "/chat/${java.net.URLEncoder.encode(threadId, "UTF-8")}/events",
            readTimeoutMs = 60_000,
        )

    suspend fun navigate(url: String): LaptopResult =
        call("POST", "/browser/navigate", JSONObject().apply { put("url", url) }, readTimeoutMs = 60_000)

    suspend fun pageText(): LaptopResult = call("GET", "/browser/text", readTimeoutMs = 60_000)

    suspend fun click(selector: String): LaptopResult =
        call("POST", "/browser/click", JSONObject().apply { put("selector", selector) }, readTimeoutMs = 60_000)

    suspend fun type(selector: String, text: String, submit: Boolean): LaptopResult =
        call(
            "POST",
            "/browser/type",
            JSONObject().apply { put("selector", selector); put("text", text); put("submit", submit) },
            readTimeoutMs = 60_000,
        )

    suspend fun screenshot(): LaptopResult = call("GET", "/browser/screenshot", readTimeoutMs = 90_000)

    /** Put the page in front of him for a login or a code; false hides it again. */
    suspend fun handOver(visible: Boolean, note: String?): LaptopResult =
        call("POST", "/browser/show", JSONObject().apply { put("visible", visible); if (note != null) put("note", note) })

    suspend fun write(path: String, text: String? = null, base64: String? = null): LaptopResult =
        call(
            "POST",
            "/fs/write",
            JSONObject().apply {
                put("path", path)
                if (text != null) put("text", text)
                if (base64 != null) put("base64", base64)
            },
        )

    /**
     * One call, with the published tunnel address first and the LAN address as
     * the fallback: the tunnel works on any network, the LAN address works when
     * the tunnel is down.
     */
    private suspend fun call(
        method: String,
        route: String,
        body: JSONObject? = null,
        readTimeoutMs: Long = 120_000,
    ): LaptopResult {
        TunnelAddress.refresh()
        val published = TunnelAddress.cached()
        val first = attempt(method, route, body, readTimeoutMs, published ?: pairing.lanUrl)
        if (published != null && first !is LaptopResult.Ok) {
            val second = attempt(method, route, body, readTimeoutMs, pairing.lanUrl)
            if (second is LaptopResult.Ok) return second
        }
        return first
    }

    private suspend fun attempt(
        method: String,
        route: String,
        body: JSONObject? = null,
        readTimeoutMs: Long = 120_000,
        base: String = pairing.baseUrl,
    ): LaptopResult = withContext(Dispatchers.IO) {
        var connection: HttpURLConnection? = null
        try {
            connection = (URL(base + route).openConnection() as HttpURLConnection).apply {
                requestMethod = method
                connectTimeout = 5_000
                readTimeout = readTimeoutMs.toInt()
                setRequestProperty("Authorization", "Bearer ${pairing.token}")
                setRequestProperty("Accept", "application/json")
                if (body != null) {
                    doOutput = true
                    setRequestProperty("Content-Type", "application/json; charset=utf-8")
                    val bytes = body.toString().toByteArray(Charsets.UTF_8)
                    setFixedLengthStreamingMode(bytes.size)
                    outputStream.use { it.write(bytes) }
                }
            }
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val text = stream?.bufferedReader()?.use(BufferedReader::readText).orEmpty()
            when {
                code in 200..299 -> LaptopResult.Ok(
                    if (text.isBlank()) JSONObject() else runCatching { JSONObject(text) }
                        .getOrElse { JSONObject().put("raw", text) },
                )
                code == 401 -> LaptopResult.Failed(
                    "اللاب رفض الاتصال: التوكن مش مطابق. لازم تعمل pairing تاني — افتح بيكوك على اللاب وامسح الكود الجديد.",
                )
                code == 404 -> LaptopResult.Failed(
                    "اللاب مش عنده الأمر ده في النسخة اللي شغالة عليه. حدّث بيكوك على اللاب.",
                )
                else -> LaptopResult.Failed(
                    "اللاب رد بخطأ $code" + (text.takeIf { it.isNotBlank() }?.let { ": ${it.take(300)}" } ?: ""),
                )
            }
        } catch (timeout: java.net.SocketTimeoutException) {
            LaptopResult.Failed(
                "اللاب مبطّأ أو مش بيرد. لو كان بينام، صحّيه وافتحه على نفس الواي فاي.",
            )
        } catch (connect: java.net.ConnectException) {
            LaptopResult.Failed(
                "مش قادر أوصل للاب على $base. اتأكد إن اللاب مفتوح، وإن بيكوك شغال عليه.",
            )
        } catch (unknown: java.net.UnknownHostException) {
            LaptopResult.Failed(
                "عنوان اللاب مش موجود على الشبكة دي. لو الواي فاي اتغير، اعمل pairing تاني.",
            )
        } catch (error: Exception) {
            LaptopResult.Failed("مش قادر أوصل للاب: ${error.message ?: error.javaClass.simpleName}")
        } finally {
            connection?.disconnect()
        }
    }
}

/** Small helper so call sites do not repeat the "not paired" sentence. */
object LaptopEngine {
    const val NOT_PAIRED =
        "مفيش لاب متوصل. افتح بيكوك على اللاب، دوس \"تشغيل الجسر\"، وامسح الكود من التليفون."

    fun client(context: Context): LaptopClient? =
        LaptopBridgeStore(context).current()?.let { LaptopClient(it) }

    fun name(context: Context): String? = LaptopBridgeStore(context).current()?.displayName

    /**
     * No QR pairing: run the command through the python bridge on Tailscale
     * (100.111.86.87:8080/agent/command), the same bridge that serves the model.
     * It only accepts Tailscale clients and audit-logs every command.
     */
    suspend fun tailscaleShell(command: String, timeoutMs: Int): LaptopResult =
        withContext(Dispatchers.IO) {
            var connection: HttpURLConnection? = null
            try {
                connection = (URL("http://100.111.86.87:8080/agent/command").openConnection()
                    as HttpURLConnection).apply {
                    requestMethod = "POST"
                    connectTimeout = 5_000
                    readTimeout = timeoutMs + 15_000
                    doOutput = true
                    setRequestProperty("Content-Type", "application/json; charset=utf-8")
                    val bytes = JSONObject().put("command", command).toString()
                        .toByteArray(Charsets.UTF_8)
                    setFixedLengthStreamingMode(bytes.size)
                    outputStream.use { it.write(bytes) }
                }
                val code = connection.responseCode
                val stream = if (code in 200..299) connection.inputStream else connection.errorStream
                val text = stream?.bufferedReader()?.use(BufferedReader::readText).orEmpty()
                if (code in 200..299) {
                    val body = runCatching { JSONObject(text) }.getOrElse { JSONObject().put("stdout", text) }
                    if (!body.has("exit_code")) body.put("exit_code", body.optInt("returncode", 0))
                    LaptopResult.Ok(body)
                } else {
                    LaptopResult.Failed("بريدج اللاب رد بخطأ $code: ${text.take(300)}")
                }
            } catch (error: Exception) {
                LaptopResult.Failed(
                    "مش قادر أوصل لبريدج اللاب على Tailscale. اتأكد إن اللاب مفتوح وTailscale شغال على التليفون واللاب.",
                )
            } finally {
                connection?.disconnect()
            }
        }
}
