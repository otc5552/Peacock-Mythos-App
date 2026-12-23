package com.openminis.app

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.SharedPreferences
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

/**
 * Peacock Mythos, frontend only.
 *
 * This activity is the whole phone app now: an Arabic RTL chat window
 * onto Peacock Bridge on the laptop (Tailscale). The model,
 * personality, memory, ecosystem and tools all live on the laptop;
 * the only setting here is the server address. Chat history is a
 * small local list so the window reopens where it left off.
 */
class MainActivity : Activity() {

    private lateinit var prefs: SharedPreferences
    private lateinit var statusView: TextView
    private lateinit var scroll: ScrollView
    private lateinit var messagesBox: LinearLayout
    private lateinit var input: EditText
    private lateinit var complexBox: CheckBox
    private lateinit var sendButton: Button
    private val io = Executors.newSingleThreadExecutor()
    private val history = mutableListOf<Pair<String, String>>() // role to text
    @Volatile private var busy = false

    private val server: String
        get() = normalizeServer(prefs.getString(KEY_SERVER, DEFAULT_SERVER) ?: DEFAULT_SERVER)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = getSharedPreferences("peacock-frontend", MODE_PRIVATE)
        window.decorView.layoutDirection = View.LAYOUT_DIRECTION_RTL
        setContentView(buildUi())
        loadHistory()
        if (history.isEmpty()) {
            addBubble("assistant", "أهلًا يا جلبي 🦚 أنا Peacock Mythos 4.5، شغال من اللاب. اكتب طلبك.")
        } else {
            history.forEach { (role, text) -> addBubble(role, text) }
        }
        checkHealth()
        checkUpdate(silent = true)
    }

    override fun onResume() {
        super.onResume()
        if (::statusView.isInitialized) checkHealth()
    }

    // ---------- UI ----------

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    private fun buildUi(): View {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.rgb(18, 18, 24))
        }

        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(14), dp(10), dp(14), dp(6))
        }
        val titleBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        titleBox.addView(TextView(this).apply {
            text = "🦚 Peacock Mythos 4.5"
            textSize = 19f
            setTextColor(Color.WHITE)
            typeface = Typeface.DEFAULT_BOLD
        })
        statusView = TextView(this).apply {
            text = "بيتحقق من اللاب…"
            textSize = 13f
            setTextColor(Color.rgb(170, 170, 185))
        }
        titleBox.addView(statusView)
        header.addView(titleBox, LinearLayout.LayoutParams(0, -2, 1f))
        header.addView(smallButton("محادثة جديدة") { newChat() })
        header.addView(smallButton("السيرفر") { serverDialog() })
        root.addView(header)

        messagesBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), dp(8), dp(12), dp(8))
        }
        scroll = ScrollView(this).apply { addView(messagesBox) }
        root.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))

        complexBox = CheckBox(this).apply {
            text = "مشروع معقد (المنظومة على اللاب: تخطيط وتنفيذ واختبار ومراجعة)"
            textSize = 13f
            setTextColor(Color.rgb(200, 200, 215))
            setPadding(dp(12), 0, dp(12), 0)
        }
        root.addView(complexBox)

        val composer = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.BOTTOM
            setPadding(dp(10), dp(4), dp(10), dp(10))
        }
        input = EditText(this).apply {
            hint = "اكتب رسالتك…"
            textSize = 16f
            setTextColor(Color.WHITE)
            setHintTextColor(Color.rgb(130, 130, 145))
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE
            maxLines = 5
            background = rounded(Color.rgb(38, 38, 50), 18)
            setPadding(dp(14), dp(10), dp(14), dp(10))
        }
        composer.addView(input, LinearLayout.LayoutParams(0, -2, 1f))
        sendButton = Button(this).apply {
            text = "إرسال"
            setOnClickListener { send() }
        }
        composer.addView(sendButton)
        root.addView(composer)
        return root
    }

    private fun smallButton(label: String, onClick: () -> Unit): Button =
        Button(this).apply {
            text = label
            textSize = 12f
            setOnClickListener { onClick() }
        }

    private fun rounded(color: Int, radiusDp: Int): GradientDrawable =
        GradientDrawable().apply {
            setColor(color)
            cornerRadius = dp(radiusDp).toFloat()
        }

    private fun addBubble(role: String, text: String): TextView {
        val mine = role == "user"
        val bubble = TextView(this).apply {
            this.text = text
            textSize = 16f
            setTextColor(Color.WHITE)
            setTextIsSelectable(true)
            background = rounded(
                if (mine) Color.rgb(94, 64, 160) else Color.rgb(42, 42, 56), 16
            )
            setPadding(dp(12), dp(9), dp(12), dp(9))
        }
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = if (mine) Gravity.START else Gravity.END
            setPadding(0, dp(3), 0, dp(3))
            addView(bubble, LinearLayout.LayoutParams(-2, -2).apply {
                width = (resources.displayMetrics.widthPixels * 0.82).toInt()
            })
        }
        messagesBox.addView(row)
        scroll.post { scroll.fullScroll(View.FOCUS_DOWN) }
        return bubble
    }

    // ---------- history (small, local, window only) ----------

    private fun loadHistory() {
        try {
            val arr = JSONArray(prefs.getString(KEY_HISTORY, "[]"))
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                history.add(o.getString("role") to o.getString("text"))
            }
        } catch (_: Exception) {
            history.clear()
        }
    }

    private fun saveHistory() {
        val trimmed = history.takeLast(60)
        val arr = JSONArray()
        trimmed.forEach { (role, text) ->
            arr.put(JSONObject().put("role", role).put("text", text.take(6000)))
        }
        prefs.edit().putString(KEY_HISTORY, arr.toString()).apply()
    }

    private fun newChat() {
        if (busy) return
        history.clear()
        saveHistory()
        messagesBox.removeAllViews()
        addBubble("assistant", "محادثة جديدة يا جلبي 🦚 اكتب طلبك.")
    }

    // ---------- settings: the server address, nothing else ----------

    private fun serverDialog() {
        val field = EditText(this).apply {
            setText(server)
            hint = DEFAULT_SERVER
            inputType = InputType.TYPE_TEXT_VARIATION_URI
            setSingleLine(true)
        }
        AlertDialog.Builder(this)
            .setTitle("عنوان سيرفر اللاب")
            .setMessage("ده الإعداد الوحيد في التطبيق. النموذج والشخصية والذاكرة والأدوات كلها على اللاب.")
            .setView(field)
            .setPositiveButton("حفظ") { _, _ ->
                prefs.edit().putString(KEY_SERVER, normalizeServer(field.text.toString())).apply()
                checkHealth()
            }
            .setNeutralButton("فحص تحديث") { _, _ -> checkUpdate(silent = false) }
            .setNegativeButton("إلغاء", null)
            .show()
    }

    // ---------- network: everything runs on the laptop ----------

    private fun checkHealth() {
        io.execute {
            val text = try {
                val body = httpGet("$server/health", 8_000)
                val o = JSONObject(body)
                val model = o.optString("display_model", "Peacock Mythos 4.5")
                val loaded = o.optBoolean("gemma_loaded", false)
                val queue = o.optJSONObject("queue")
                val running = queue?.optBoolean("running", false) == true
                when {
                    !o.optBoolean("ok", false) -> "⚠️ اللاب رد بس فيه مشكلة"
                    !loaded -> "🟡 $model — النموذج بيحمّل على اللاب"
                    running -> "🟢 $model — شغال وبيرد على طلب دلوقتي"
                    else -> "🟢 $model — متصل باللاب وجاهز"
                }
            } catch (e: Exception) {
                "🔴 مش واصل للاب — اتأكد إن Tailscale شغال واللاب مفتوح"
            }
            runOnUiThread { statusView.text = text }
        }
    }

    private fun send() {
        val text = input.text.toString().trim()
        if (text.isEmpty() || busy) return
        input.setText("")
        busy = true
        sendButton.isEnabled = false
        history.add("user" to text)
        addBubble("user", text)
        saveHistory()
        if (complexBox.isChecked) runEcosystem(text) else runChat()
    }

    private fun finishBusy(reply: String) {
        runOnUiThread {
            busy = false
            sendButton.isEnabled = true
            if (reply.isNotBlank()) {
                history.add("assistant" to reply)
                saveHistory()
            }
            checkHealth()
        }
    }

    /** Streaming chat against the laptop bridge; no system prompt or
     *  tools are added here — the backend owns all of that. */
    private fun runChat() {
        val bubble = addBubble("assistant", "بيفكر…")
        io.execute {
            val reply = StringBuilder()
            try {
                val messages = JSONArray()
                history.takeLast(24).forEach { (role, text) ->
                    messages.put(JSONObject().put("role", role).put("content", text))
                }
                val payload = JSONObject()
                    .put("model", "peacock-mythos-4.4")
                    .put("messages", messages)
                    .put("stream", true)
                val conn = open("$server/v1/chat/completions", 1_800_000)
                conn.outputStream.use { it.write(payload.toString().toByteArray(Charsets.UTF_8)) }
                if (conn.responseCode !in 200..299) {
                    throw RuntimeException("HTTP ${conn.responseCode}")
                }
                BufferedReader(InputStreamReader(conn.inputStream, Charsets.UTF_8)).use { reader ->
                    while (true) {
                        val line = reader.readLine() ?: break
                        val delta = parseSseDelta(line) ?: continue
                        reply.append(delta)
                        val snapshot = reply.toString()
                        runOnUiThread {
                            bubble.text = snapshot
                            scroll.post { scroll.fullScroll(View.FOCUS_DOWN) }
                        }
                    }
                }
                if (reply.isBlank()) reply.append("اللاب رد برد فاضي، جرّب تاني.")
            } catch (e: Exception) {
                if (reply.isBlank()) {
                    reply.append("مش قادر أوصل للنموذج على اللاب دلوقتي. اتأكد إن اللاب مفتوح وTailscale شغال، وجرّب تاني.")
                }
            }
            val finalText = reply.toString()
            runOnUiThread { bubble.text = finalText }
            finishBusy(finalText)
        }
    }

    /** Complex project mode: the ecosystem on the laptop plans,
     *  executes, tests and reviews; the phone only shows progress. */
    private fun runEcosystem(goal: String) {
        val bubble = addBubble("assistant", "المنظومة بدأت على اللاب…")
        io.execute {
            var finalText = ""
            try {
                val startedAt = System.currentTimeMillis()
                val poller = Thread {
                    while (!Thread.currentThread().isInterrupted) {
                        try {
                            Thread.sleep(15_000)
                            val status = JSONObject(httpGet("$server/eco/status", 10_000))
                            val tasks = status.optJSONArray("eco_tasks")
                            val last = if (tasks != null && tasks.length() > 0)
                                tasks.getJSONObject(tasks.length() - 1) else null
                            val progress = last?.optJSONObject("progress")?.toString() ?: ""
                            val mins = (System.currentTimeMillis() - startedAt) / 60_000
                            runOnUiThread {
                                bubble.text = "المنظومة شغالة على اللاب… عدّى $mins دقيقة" +
                                    if (progress.isNotBlank() && progress != "{}")
                                        "\nالتقدم: $progress" else ""
                            }
                        } catch (_: InterruptedException) {
                            return@Thread
                        } catch (_: Exception) {
                            // keep polling; the run call itself decides the result
                        }
                    }
                }
                poller.isDaemon = true
                poller.start()
                try {
                    val payload = JSONObject()
                        .put("goal", goal)
                        .put("force_complex", true)
                        .put("max_slices", 6)
                    val body = httpPost("$server/eco/run", payload.toString(), 7_200_000)
                    val task = JSONObject(body).optJSONObject("task")
                    val summary = task?.optString("summary")?.trim().orEmpty()
                    val status = task?.optString("status").orEmpty()
                    finalText = when {
                        summary.isNotBlank() -> summary
                        status == "done" -> "المنظومة خلّصت من غير ملخص."
                        else -> "المنظومة وقفت بحالة: $status — تقدر تكملها من اللاب."
                    }
                } finally {
                    poller.interrupt()
                }
            } catch (e: Exception) {
                finalText = "مش قادر أوصل لمنظومة اللاب دلوقتي. اتأكد إن اللاب مفتوح وTailscale شغال."
            }
            runOnUiThread { bubble.text = finalText }
            finishBusy(finalText)
        }
    }

    // ---------- updates: same GitHub Releases path as before ----------

    private fun checkUpdate(silent: Boolean) {
        io.execute {
            try {
                val body = httpGet(
                    "https://api.github.com/repos/otc5552/Peacock-Mythos-App/releases?per_page=10",
                    10_000
                )
                val releases = JSONArray(body)
                var bestTag: String? = null
                var bestCode = -1
                var bestUrl: String? = null
                for (i in 0 until releases.length()) {
                    val rel = releases.getJSONObject(i)
                    val tag = rel.optString("tag_name")
                    val code = versionCodeOf(tag) ?: continue
                    if (code <= bestCode) continue
                    val assets = rel.optJSONArray("assets") ?: continue
                    for (j in 0 until assets.length()) {
                        val asset = assets.getJSONObject(j)
                        if (asset.optString("name") == "app-debug.apk") {
                            bestTag = tag
                            bestCode = code
                            bestUrl = asset.optString("browser_download_url")
                        }
                    }
                }
                val current = packageManager.getPackageInfo(packageName, 0).longVersionCode.toInt()
                if (bestTag != null && bestCode > current && bestUrl != null) {
                    val url = bestUrl
                    runOnUiThread {
                        AlertDialog.Builder(this)
                            .setTitle("في تحديث جديد")
                            .setMessage("إصدار $bestTag جاهز. التثبيت فوق النسخة الحالية من غير حذف.")
                            .setPositiveButton("تنزيل") { _, _ ->
                                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                            }
                            .setNegativeButton("بعدين", null)
                            .show()
                    }
                } else if (!silent) {
                    runOnUiThread {
                        Toast.makeText(this, "انت على أحدث إصدار", Toast.LENGTH_SHORT).show()
                    }
                }
            } catch (_: Exception) {
                if (!silent) runOnUiThread {
                    Toast.makeText(this, "مش قادر أفحص التحديثات دلوقتي", Toast.LENGTH_SHORT).show()
                }
            }
        }
    }

    // ---------- tiny HTTP helpers ----------

    private fun open(url: String, readTimeoutMs: Int): HttpURLConnection =
        (URL(url).openConnection() as HttpURLConnection).apply {
            connectTimeout = 10_000
            readTimeout = readTimeoutMs
            requestMethod = "POST"
            doOutput = true
            setRequestProperty("Content-Type", "application/json; charset=utf-8")
            setRequestProperty("Authorization", "Bearer peacock-frontend")
        }

    private fun httpGet(url: String, timeoutMs: Int): String {
        val conn = (URL(url).openConnection() as HttpURLConnection).apply {
            connectTimeout = 8_000
            readTimeout = timeoutMs
        }
        if (conn.responseCode !in 200..299) throw RuntimeException("HTTP ${conn.responseCode}")
        return conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
    }

    private fun httpPost(url: String, json: String, readTimeoutMs: Int): String {
        val conn = open(url, readTimeoutMs)
        conn.outputStream.use { it.write(json.toByteArray(Charsets.UTF_8)) }
        val stream = if (conn.responseCode in 200..299) conn.inputStream else conn.errorStream
        val body = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } ?: ""
        if (conn.responseCode !in 200..299) throw RuntimeException("HTTP ${conn.responseCode}: $body")
        return body
    }

    companion object {
        private const val KEY_SERVER = "server"
        private const val KEY_HISTORY = "history"
        const val DEFAULT_SERVER = "http://100.111.86.87:8080"

        fun normalizeServer(raw: String): String {
            var s = raw.trim().trimEnd('/')
            if (s.isEmpty()) return DEFAULT_SERVER
            if (!s.startsWith("http://") && !s.startsWith("https://")) s = "http://$s"
            if (s.endsWith("/v1")) s = s.removeSuffix("/v1")
            return s
        }

        /** One SSE line from /v1/chat/completions to its text delta. */
        fun parseSseDelta(line: String): String? {
            val trimmed = line.trim()
            if (!trimmed.startsWith("data:")) return null
            val data = trimmed.removePrefix("data:").trim()
            if (data.isEmpty() || data == "[DONE]") return null
            return try {
                val choices = JSONObject(data).optJSONArray("choices") ?: return null
                if (choices.length() == 0) return null
                val choice = choices.getJSONObject(0)
                val delta = choice.optJSONObject("delta")
                // optString returns the literal "null" for a JSON null
                // (the role-only first chunk), so check isNull first.
                fun textOf(obj: JSONObject?): String? =
                    if (obj == null || obj.isNull("content")) null
                    else obj.optString("content").takeIf { it.isNotEmpty() }
                textOf(delta) ?: textOf(choice.optJSONObject("message"))
            } catch (_: Exception) {
                null
            }
        }

        /** v1.0.<run> tags to the CI version code 1000 + run. */
        fun versionCodeOf(tag: String): Int? {
            val parts = tag.removePrefix("v").split(".")
            if (parts.size != 3 || parts[0] != "1" || parts[1] != "0") return null
            val run = parts[2].toIntOrNull() ?: return null
            return 1000 + run
        }
    }
}
