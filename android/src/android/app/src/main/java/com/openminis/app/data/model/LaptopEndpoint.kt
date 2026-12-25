package com.openminis.app.data.model

import java.net.HttpURLConnection
import java.net.URL

/**
 * Where the laptop is, right now.
 *
 * The phone reaches the laptop through a Cloudflare quick tunnel, and a quick
 * tunnel gets a new address every time it starts. The laptop publishes the
 * current one to a public topic (see scripts/tunnel-supervisor.ps1); this reads
 * it and swaps it in for any provider that points at the laptop.
 *
 * It never blocks a caller: [resolve] answers with the last address it saw and
 * asks for a refresh in the background at most once every five minutes.
 */
object LaptopEndpoint {

    private const val TOPIC =
        "https://ntfy.sh/peacock-tunnel-9f3c1a7b2e5d4c60/raw?poll=1&since=all"
    // since=all, not a relative window: the address is published only when the
    // tunnel starts or changes, so a quiet two-hour-old message is normal and
    // a 1h window would come back empty and push the app back to the LAN
    // address. The topic keeps about twelve hours of messages.
    private const val TTL_MS = 5 * 60 * 1000L

    @Volatile private var published: String? = null
    @Volatile private var fetchedAt: Long = 0L
    @Volatile private var inFlight = false

    /** True for a base URL that points at the laptop rather than a public API. */
    fun isLaptop(url: String?): Boolean {
        if (url.isNullOrBlank()) return false
        val u = url.lowercase()
        return u.contains(":8080") ||
            u.contains("100.111.86.87") ||
            u.contains(".trycloudflare.com") ||
            u.contains("peacock-bridge")
    }

    /**
     * The base URL to actually call: the published tunnel address when this is
     * a laptop provider and an address is known, otherwise the URL as given.
     * Any path and query after the host are kept.
     */
    fun resolve(url: String?): String? {
        if (url.isNullOrBlank()) return url
        if (!isLaptop(url)) return url
        refreshInBackground()
        val host = published ?: return url
        val schemeEnd = url.indexOf("://")
        if (schemeEnd < 0) return url
        val afterScheme = url.substring(schemeEnd + 3)
        val pathStart = afterScheme.indexOf('/')
        val path = if (pathStart >= 0) afterScheme.substring(pathStart) else ""
        return host.trimEnd('/') + path
    }

    private fun refreshInBackground() {
        val now = System.currentTimeMillis()
        if (inFlight) return
        if (published != null && now - fetchedAt < TTL_MS) return
        inFlight = true
        Thread {
            try {
                val connection = (URL(TOPIC).openConnection() as HttpURLConnection).apply {
                    connectTimeout = 5_000
                    readTimeout = 8_000
                    setRequestProperty("User-Agent", "peacock-app")
                }
                if (connection.responseCode in 200..299) {
                    val text = connection.inputStream.bufferedReader().use { it.readText() }
                    // The topic is a log, oldest first: the newest address is
                    // the last line that looks like one.
                    val newest = text.lineSequence()
                        .map { it.trim() }
                        .lastOrNull { it.startsWith("https://") && it.contains(".trycloudflare.com") }
                    if (newest != null) {
                        published = newest
                        fetchedAt = System.currentTimeMillis()
                    }
                }
                connection.disconnect()
            } catch (_: Throwable) {
                // Offline, or the topic is unreachable: keep the last address.
            } finally {
                inFlight = false
            }
        }.apply { isDaemon = true }.start()
    }
}
