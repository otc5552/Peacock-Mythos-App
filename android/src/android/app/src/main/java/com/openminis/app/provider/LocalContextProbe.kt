package com.openminis.app.provider

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/**
 * Ask a local model server how big its context window really is.
 *
 * A model running on the user's own machine is started with a `num_ctx` (or the app that
 * launches it picks one), and that number is the truth. The catalogue does not know it and a
 * guess from the model id is wrong in the one direction that breaks the chat: too big, so the
 * request goes out over the real limit and the server refuses it with a context-window error.
 *
 * Two shapes are common and both are cheap to ask:
 * - llama.cpp's server answers `GET /props` with `default_generation_settings.n_ctx`.
 * - Ollama answers `GET /api/ps` with the running models and their `context_length`, and
 *   `POST /api/show` with the model's own `*.context_length` even when it is not loaded.
 *
 * Anything else returns null and the caller keeps its configured number. Nothing here guesses,
 * and [answeredFor] lets the settings screen say so instead of showing a guess as a fact.
 */
object LocalContextProbe {
    private const val TIMEOUT_MS = 2_500

    /** Roots that answered with a real number this session; anything else is still a guess. */
    private val answered = java.util.Collections.synchronizedSet(mutableSetOf<String>())

    fun answeredFor(baseUrl: String): Boolean = root(baseUrl) in answered

    private fun root(baseUrl: String): String =
        baseUrl.trimEnd('/').removeSuffix("/v1").trimEnd('/')

    /** The window the server says it is running with, or null when it does not say. */
    suspend fun probe(baseUrl: String, modelId: String? = null): Int? = withContext(Dispatchers.IO) {
        val root = root(baseUrl)
        if (root.isEmpty()) return@withContext null
        val found = llamaProps(root) ?: ollamaRunning(root) ?: ollamaShow(root, modelId)
        if (found != null) answered.add(root)
        found
    }

    private fun post(url: String, body: String): String? = try {
        val connection = (URL(url).openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            connectTimeout = TIMEOUT_MS
            readTimeout = TIMEOUT_MS
            doOutput = true
            setRequestProperty("Content-Type", "application/json")
            setRequestProperty("Accept", "application/json")
        }
        try {
            connection.outputStream.use { it.write(body.toByteArray()) }
            if (connection.responseCode in 200..299) {
                connection.inputStream.bufferedReader().use { it.readText() }
            } else {
                null
            }
        } finally {
            connection.disconnect()
        }
    } catch (_: Exception) {
        null
    }

    private fun get(url: String): String? = try {
        val connection = (URL(url).openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = TIMEOUT_MS
            readTimeout = TIMEOUT_MS
            setRequestProperty("Accept", "application/json")
        }
        try {
            if (connection.responseCode in 200..299) {
                connection.inputStream.bufferedReader().use { it.readText() }
            } else {
                null
            }
        } finally {
            connection.disconnect()
        }
    } catch (_: Exception) {
        null
    }

    /**
     * llama.cpp's server, which is what `unsloth run` starts underneath: `GET /props` answers
     * `default_generation_settings.n_ctx`. Unsloth also serves it next to its own API at
     * `/v1/props`, so both are tried before giving up.
     */
    private fun llamaProps(root: String): Int? {
        for (path in listOf("$root/props", "$root/v1/props")) {
            val body = get(path) ?: continue
            val found = runCatching {
                val json = JSONObject(body)
                val generation = json.optJSONObject("default_generation_settings")
                val candidates = listOf(
                    generation?.optInt("n_ctx", 0) ?: 0,
                    json.optInt("n_ctx", 0),
                    json.optInt("context_length", 0),
                    generation?.optInt("context_length", 0) ?: 0,
                )
                candidates.firstOrNull { it > 0 }
            }.getOrNull()
            if (found != null) return found
        }
        return null
    }

    /** Ollama: `POST /api/show {"model": id}` answers `model_info["<arch>.context_length"]`. */
    private fun ollamaShow(root: String, modelId: String?): Int? {
        if (modelId.isNullOrBlank()) return null
        val body = JSONObject().put("model", modelId).toString()
        return post("$root/api/show", body)?.let { text ->
            runCatching {
                val info = JSONObject(text).optJSONObject("model_info") ?: return@runCatching null
                var found: Int? = null
                for (key in info.keys()) {
                    if (!key.endsWith(".context_length")) continue
                    val value = info.optInt(key, 0)
                    if (value > 0 && (found == null || value < found!!)) found = value
                }
                found
            }.getOrNull()
        }
    }

    private fun ollamaRunning(root: String): Int? = get("$root/api/ps")?.let { body ->
        runCatching {
            val models = JSONObject(body).optJSONArray("models") ?: return@runCatching null
            var smallest: Int? = null
            for (i in 0 until models.length()) {
                val ctx = models.getJSONObject(i).optInt("context_length", 0)
                if (ctx > 0 && (smallest == null || ctx < smallest!!)) smallest = ctx
            }
            smallest
        }.getOrNull()
    }
}
