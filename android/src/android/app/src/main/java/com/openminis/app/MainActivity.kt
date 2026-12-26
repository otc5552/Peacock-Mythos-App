package com.openminis.app

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.speech.RecognizerIntent
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

/**
 * Peacock Mythos 4.5 — light Arabic RTL frontend.
 *
 * Black/gold window: circular peacock avatar header, mustard user
 * bubbles, dark grey replies, rounded composer and a side drawer.
 * Messages go to the agent API; sensitive actions return an approval
 * card here and only run after the user approves. Level D actions
 * (irreversible) need a separate explicit two-step confirmation.
 * No internal addresses, hosts or secrets are ever shown in the UI.
 */
class MainActivity : Activity() {

    private lateinit var prefs: SharedPreferences
    private lateinit var statusView: TextView
    private lateinit var scroll: ScrollView
    private lateinit var messagesBox: LinearLayout
    private lateinit var input: EditText
    private lateinit var sendButton: Button
    private lateinit var drawer: View
    private lateinit var scrim: View
    private val io = Executors.newSingleThreadExecutor()
    private val mainHandler = android.os.Handler(android.os.Looper.getMainLooper())
    private val history = mutableListOf<Pair<String, String>>()
    @Volatile private var busy = false
    private var ecoMode = false
    @Volatile private var eventsRunning = false
    private var eventsThread: Thread? = null

    private val server: String
        get() = normalizeServer(prefs.getString(KEY_SERVER, DEFAULT_SERVER) ?: DEFAULT_SERVER)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = getSharedPreferences("peacock-frontend", MODE_PRIVATE)
        window.decorView.layoutDirection = View.LAYOUT_DIRECTION_RTL
        window.statusBarColor = BLACK
        window.navigationBarColor = BLACK
        setContentView(buildUi())
        loadHistory()
        if (history.isEmpty()) {
            addBubble("assistant",
                "أهلًا  🦚 أنا Peacock Mythos 4.5، بنفّذ أوامر فعلًا: ملفات وأوامر وبحث ومنظومة. اكتب طلبك، والأمر الحساس هيظهرلك بطاقة موافقة قبل ما يتنفذ.")
        } else {
            history.forEach { (role, text) -> addBubble(role, text) }
        }
        createNotificationChannel()
        requestPhonePermissions()
        explainNotificationsOnce()
        startEventPolling()
        checkHealth()
        checkUpdate(silent = true)
        // Automation hook, for the emulator run that proves the phone reaches
        // the laptop: `adb shell am start -n com.peacockai.mythos/.MainActivity
        // --es prompt "..."` types that request and sends it. Only an intent
        // that carries the extra can trigger it, so a normal launch is unchanged.
        // A pending request can arrive two ways: an intent extra (a short
        // ASCII prompt survives `am start`) or a preference the harness wrote
        // (Arabic does not survive the adb shell, which split "اقرأ الملف" into
        // a package name - measured 21:35). The preference is read first.
        val pendingPref = prefs.getString(KEY_PENDING_PROMPT, "") ?: ""
        val pendingIntent = intent?.getStringExtra("prompt") ?: ""
        val pending = pendingPref.ifBlank { pendingIntent }
        if (pending.isNotBlank()) {
            input.postDelayed({
                // Log what the harness cannot see from outside: whether the
                // send actually started, and if it did not, why. A silent
                // no-op here cost a whole measurement round (26 Dec 02:36:
                // 29 cases, zero requests reached the backend).
                android.util.Log.i("PeacockChat", "pending prompt, busy=" + busy)
                input.setText(pending)
                if (busy) {
                    android.util.Log.i("PeacockChat", "busy, prompt kept for later")
                } else {
                    prefs.edit().putString(KEY_PENDING_PROMPT, "").apply()
                    send()
                }
            }, 1200)
        }
        if (pending.isBlank()) {
            input.postDelayed({ resumePendingJob() }, 1500)
        }
    }

    override fun onResume() {
        super.onResume()
        if (::statusView.isInitialized) checkHealth()
        io.execute { pollEventsOnce() }
    }

    override fun onDestroy() {
        eventsRunning = false
        eventsThread?.interrupt()
        super.onDestroy()
    }

    private fun requestPhonePermissions() {
        // Microphone is requested at first use (voice button), not on
        // launch, so it never collides with the notifications dialog.
    }

    /** Arabic explanation before the system notification prompt, once. */
    private fun explainNotificationsOnce() {
        if (Build.VERSION.SDK_INT < 33) return
        if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) ==
            PackageManager.PERMISSION_GRANTED) return
        if (prefs.getBoolean(KEY_NOTIF_ASKED, false)) return
        prefs.edit().putBoolean(KEY_NOTIF_ASKED, true).apply()
        AlertDialog.Builder(this)
            .setTitle("🔔 إشعارات Peacock")
            .setMessage("هنبعتلك إشعار على الموبايل لما: تتم كتابة آمنة، " +
                "أو مهمة تخلص، أو مهمة تفشل، أو إجراء يحتاج موافقتك. " +
                "تقدر تقفل الإشعارات أي وقت من إعدادات أندرويد.")
            .setPositiveButton("فعّل الإشعارات") { _, _ ->
                requestPermissions(
                    arrayOf(Manifest.permission.POST_NOTIFICATIONS), 7)
            }
            .setNegativeButton("مش دلوقتي", null)
            .show()
    }

    @Deprecated("Deprecated in Java")
    override fun onRequestPermissionsResult(requestCode: Int,
            permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        // Reflect the real permission state in settings immediately.
        if (::settingsPanel.isInitialized &&
            settingsPanel.visibility == View.VISIBLE) refreshSettings()
        if (permissions.contains(Manifest.permission.POST_NOTIFICATIONS) &&
            grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED) {
            createNotificationChannel()
            io.execute { pollEventsOnce() }
        }
    }

    // ---------- UI: black + gold, like the reference layout ----------

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    private fun rounded(color: Int, radiusDp: Int, stroke: Int = 0): GradientDrawable =
        GradientDrawable().apply {
            setColor(color)
            cornerRadius = dp(radiusDp).toFloat()
            if (stroke != 0) setStroke(dp(1), stroke)
        }

    private fun circleButton(label: String, sizeDp: Int = 52, onClick: () -> Unit): Button =
        Button(this).apply {
            text = label
            textSize = 19f
            setTextColor(Color.WHITE)
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(DARK)
            }
            minWidth = 0; minimumWidth = 0; minHeight = 0; minimumHeight = 0
            setPadding(0, 0, 0, 0)
            layoutParams = LinearLayout.LayoutParams(dp(sizeDp), dp(sizeDp))
                .apply { setMargins(dp(4), 0, dp(4), 0) }
            setOnClickListener { onClick() }
        }

    private fun buildUi(): View {
        val frame = FrameLayout(this).apply { setBackgroundColor(BLACK) }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(BLACK)
        }

        // Header: side circles, centre avatar + name pill
        val header = FrameLayout(this).apply { setPadding(dp(12), dp(10), dp(12), 0) }
        val leftBtns = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            addView(circleButton("✏️") { newChat() })
            addView(circleButton("⚙️") { toggleSettings(true) })
        }
        header.addView(leftBtns, FrameLayout.LayoutParams(-2, -2, Gravity.START or Gravity.TOP))
        header.addView(circleButton("☰") { toggleDrawer(true) },
            FrameLayout.LayoutParams(dp(52), dp(52), Gravity.END or Gravity.TOP))

        val centre = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
        }
        centre.addView(TextView(this).apply {
            text = "🦚"
            textSize = 44f
            gravity = Gravity.CENTER
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(Color.rgb(24, 18, 4))
                setStroke(dp(2), GOLD)
            }
            layoutParams = LinearLayout.LayoutParams(dp(92), dp(92))
        })
        val namePill = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            background = rounded(DARK, 26)
            setPadding(dp(22), dp(7), dp(22), dp(8))
            layoutParams = LinearLayout.LayoutParams(-2, -2)
                .apply { topMargin = -dp(16) }
        }
        namePill.addView(TextView(this).apply {
            text = "Peacock Mythos 4.5"
            textSize = 17f
            setTextColor(Color.WHITE)
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
        })
        statusView = TextView(this).apply {
            text = "بيتحقق…"
            textSize = 12.5f
            setTextColor(Color.rgb(190, 190, 200))
            gravity = Gravity.CENTER
        }
        namePill.addView(statusView)
        centre.addView(namePill)
        header.addView(centre, FrameLayout.LayoutParams(-2, -2, Gravity.CENTER_HORIZONTAL))
        root.addView(header)

        // Quick action chips
        val chips = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(dp(10), dp(8), dp(10), dp(2))
        }
        listOf(
            "🖥 الحالة" to "اعرض التاريخ والوقت وحالة Peacock",
            "🐙 افحص GitHub" to "افحص مستودعاتي على GitHub واعرض آخر نشاط",
            "📁 ملفاتي" to "اعرض ملفاتي",
            "🧠 المنظومة" to "اعرض حالة Peacock: الذاكرة والمهام والمشاريع"
        ).forEach { (label, prompt) ->
            chips.addView(Button(this).apply {
                text = label
                textSize = 13f
                setTextColor(GOLD_LIGHT)
                background = rounded(DARK, 20, Color.rgb(90, 74, 20))
                minWidth = 0; minimumWidth = 0
                setPadding(dp(14), dp(4), dp(14), dp(4))
                layoutParams = LinearLayout.LayoutParams(-2, -2)
                    .apply { setMargins(dp(3), 0, dp(3), 0) }
                setOnClickListener { sendText(prompt) }
            })
        }
        chips.addView(Button(this).apply {
            text = "🏗 مشروع معقد"
            textSize = 13f
            setTextColor(Color.WHITE)
            background = rounded(MUSTARD, 20)
            minWidth = 0; minimumWidth = 0
            setPadding(dp(14), dp(4), dp(14), dp(4))
            setOnClickListener {
                ecoMode = !ecoMode
                toast(if (ecoMode) "وضع المشروع المعقد: المنظومة هتخطط وتنفذ وتختبر"
                      else "رجعنا لوضع التنفيذ العادي")
            }
        })
        root.addView(HorizontalScrollView(this).apply {
            isHorizontalScrollBarEnabled = false
            addView(chips)
        })

        messagesBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(14), dp(6), dp(14), dp(6))
        }
        scroll = ScrollView(this).apply { addView(messagesBox) }
        root.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))

        // Composer pill: + | مراسلة | mic | send
        val composer = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = rounded(DARK, 30)
            setPadding(dp(8), dp(4), dp(8), dp(4))
            layoutParams = LinearLayout.LayoutParams(-1, -2)
                .apply { setMargins(dp(12), dp(4), dp(12), dp(6)) }
        }
        composer.addView(circleButton("＋", 44) { plusMenu() })
        input = EditText(this).apply {
            hint = "مراسلة"
            textSize = 17f
            setTextColor(Color.WHITE)
            setHintTextColor(Color.rgb(180, 180, 190))
            setBackgroundColor(Color.TRANSPARENT)
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE
            maxLines = 5
            setPadding(dp(6), dp(8), dp(6), dp(8))
        }
        composer.addView(input, LinearLayout.LayoutParams(0, -2, 1f))
        composer.addView(circleButton("🎙", 44) { voiceInput() })
        sendButton = Button(this).apply {
            text = "➤"
            textSize = 18f
            setTextColor(Color.WHITE)
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(MUSTARD)
            }
            minWidth = 0; minimumWidth = 0; minHeight = 0; minimumHeight = 0
            setPadding(0, 0, 0, 0)
            layoutParams = LinearLayout.LayoutParams(dp(46), dp(46))
            setOnClickListener { send() }
        }
        composer.addView(sendButton)
        root.addView(composer)


        frame.addView(root)

        // Drawer + scrim
        scrim = View(this).apply {
            setBackgroundColor(Color.argb(140, 0, 0, 0))
            visibility = View.GONE
            setOnClickListener { toggleDrawer(false) }
        }
        frame.addView(scrim, FrameLayout.LayoutParams(-1, -1))
        drawer = buildDrawer()
        drawer.visibility = View.GONE
        frame.addView(drawer, FrameLayout.LayoutParams(
            (resources.displayMetrics.widthPixels * 0.84).toInt(), -1, Gravity.END))
        sectionPanel = buildSection()
        frame.addView(sectionPanel, FrameLayout.LayoutParams(-1, -1))
        settingsPanel = buildSettings()
        frame.addView(settingsPanel, FrameLayout.LayoutParams(-1, -1))
        return frame
    }

    private fun buildDrawer(): View {
        val panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(BLACK)
            setPadding(dp(20), dp(26), dp(20), dp(16))
        }
        panel.addView(TextView(this).apply {
            text = "Peacock Mythos 4.5"
            textSize = 24f
            setTextColor(Color.WHITE)
            typeface = Typeface.DEFAULT_BOLD
        })
        panel.addView(TextView(this).apply {
            text = "الأقسام"
            textSize = 13f
            setTextColor(Color.rgb(150, 150, 160))
            setPadding(0, dp(18), 0, dp(10))
        })
        fun item(icon: String, label: String, selected: Boolean = false,
                 action: () -> Unit): View =
            TextView(this).apply {
                text = "$icon   $label"
                textSize = 18f
                setTextColor(Color.WHITE)
                if (selected) background = rounded(DARK, 18)
                setPadding(dp(16), dp(13), dp(16), dp(13))
                setOnClickListener { toggleDrawer(false); action() }
            }
        panel.addView(item("💬", "دردشة أساسية", true) { })
        panel.addView(item("✏️", "محادثة جديدة") { newChat() })
        panel.addView(item("🧠", "الذاكرة") {
            sendText("استرجع من ذاكرتك أهم المعلومات المحفوظة عني وعن مشاريعي واعرضها") })
        panel.addView(item("📁", "ملفاتي") {
            sendText("اعرض ملفاتي") })
        panel.addView(item("🐙", "GitHub") {
            sendText("افحص مستودعاتي على GitHub واعرض آخر نشاط") })
        panel.addView(item("🏗", "مشروع معقد") {
            ecoMode = true
            toast("اكتب هدف المشروع وابعته، المنظومة هتبنيه")
            input.requestFocus()
        })
        panel.addView(item("📰", "الموجز") { openSection("feed") })
        panel.addView(item("💡", "الأفكار") { openSection("ideas") })
        panel.addView(item("✅", "الأهداف") { openSection("goals") })
        panel.addView(item("🗂", "المكتبة") { openSection("library") })
        panel.addView(item("🧾", "سجل النشاط") { openSection("activity") })
        panel.addView(item("🧩", "المهام") { openSection("tasks") })
        panel.addView(item("🔌", "التكاملات") { openSection("integrations") })
        panel.addView(item("⚙️", "إعدادات الواجهة") { toggleSettings(true) })
        panel.addView(TextView(this).apply {
            text = "كل قسم هنا بيتنفذ فعلًا."
            textSize = 14f
            setTextColor(Color.rgb(170, 170, 180))
            setPadding(0, dp(18), 0, dp(10))
        })
        panel.addView(View(this), LinearLayout.LayoutParams(-1, 0, 1f))
        val bottom = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        bottom.addView(circleButton("✏️", 54) { newChat() })
        bottom.addView(Button(this).apply {
            text = "🔍  بحث"
            textSize = 16f
            setTextColor(Color.WHITE)
            background = rounded(DARK, 28)
            layoutParams = LinearLayout.LayoutParams(0, dp(54), 1f)
                .apply { setMargins(dp(8), 0, dp(8), 0) }
            setOnClickListener {
                toggleDrawer(false)
                input.setText("ابحث في الويب عن: ")
                input.setSelection(input.text.length)
                input.requestFocus()
            }
        })
        bottom.addView(circleButton("⚙️", 54) { toggleDrawer(false); toggleSettings(true) })
        panel.addView(bottom)
        return ScrollView(this).apply { setBackgroundColor(BLACK); addView(panel) }
    }

    private fun toggleDrawer(open: Boolean) {
        drawer.visibility = if (open) View.VISIBLE else View.GONE
        scrim.visibility = if (open) View.VISIBLE else View.GONE
    }

    private fun toast(msg: String) =
        Toast.makeText(this, sanitizeUiText(msg), Toast.LENGTH_SHORT).show()

    private fun quickActions() {
        val labels = arrayOf(
            "🖥 الحالة", "🐙 افحص GitHub", "📁 ملفاتي",
            "🔍 بحث في الويب", "🏗 مشروع معقد بالمنظومة", "⚙️ إعدادات الواجهة")
        AlertDialog.Builder(this)
            .setTitle("تنفيذ")
            .setItems(labels) { _, which ->
                when (which) {
                    0 -> sendText("اعرض التاريخ والوقت وحالة Peacock")
                    1 -> sendText("افحص مستودعاتي على GitHub واعرض آخر نشاط")
                    2 -> sendText("اعرض ملفاتي")
                    3 -> { input.setText("ابحث في الويب عن: ")
                           input.setSelection(input.text.length); input.requestFocus() }
                    4 -> { ecoMode = true
                           toast("اكتب هدف المشروع وابعته، المنظومة هتبنيه")
                           input.requestFocus() }
                    5 -> toggleSettings(true)
                }
            }.show()
    }

    private fun plusMenu() {
        val labels = arrayOf(
            "📄 إرفاق ملف نصي", "📍 إرسال موقعي",
            "👤 جهة اتصال", "📅 حدث في التقويم", "⚙️ تنفيذ")
        AlertDialog.Builder(this)
            .setTitle("إضافة")
            .setItems(labels) { _, which ->
                when (which) {
                    0 -> {
                        val intent = Intent(Intent.ACTION_GET_CONTENT)
                            .setType("text/*")
                            .addCategory(Intent.CATEGORY_OPENABLE)
                        @Suppress("DEPRECATION")
                        startActivityForResult(intent, 43)
                    }
                    1 -> sendLocation()
                    2 -> {
                        requestPermissions(
                            arrayOf(Manifest.permission.READ_CONTACTS), 7)
                        @Suppress("DEPRECATION")
                        startActivityForResult(Intent(Intent.ACTION_PICK,
                            android.provider.ContactsContract.Contacts.CONTENT_URI), 45)
                    }
                    3 -> {
                        requestPermissions(
                            arrayOf(Manifest.permission.WRITE_CALENDAR), 7)
                        val intent = Intent(Intent.ACTION_INSERT)
                            .setData(android.provider.CalendarContract.Events.CONTENT_URI)
                            .putExtra(android.provider.CalendarContract.Events.TITLE,
                                "موعد من Peacock")
                        startActivity(intent)
                    }
                    4 -> quickActions()
                }
            }.show()
    }

    private fun sendLocation() {
        if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) !=
            PackageManager.PERMISSION_GRANTED) {
            requestPermissions(
                arrayOf(Manifest.permission.ACCESS_FINE_LOCATION), 7)
            toast("فعّل صلاحية الموقع وبعدين جرّب تاني")
            return
        }
        try {
            val lm = getSystemService(LOCATION_SERVICE)
                as android.location.LocationManager
            val loc = lm.getLastKnownLocation(
                android.location.LocationManager.GPS_PROVIDER)
                ?: lm.getLastKnownLocation(
                    android.location.LocationManager.NETWORK_PROVIDER)
            if (loc != null) {
                input.setText("موقعي الحالي: ${loc.latitude}, ${loc.longitude} — ")
                input.setSelection(input.text.length)
            } else toast("الموقع لسه مش جاهز، شغّل GPS وجرّب تاني")
        } catch (_: Exception) { toast("مش قادر أقرأ الموقع دلوقتي") }
    }

    private fun voiceInput() {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) !=
            PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), 7)
            toast("فعّل صلاحية الميكروفون للإملاء الصوتي وبعدين جرّب تاني")
            return
        }
        try {
            val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                    RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ar-EG")
                putExtra(RecognizerIntent.EXTRA_PROMPT, "اتكلم")
            }
            @Suppress("DEPRECATION")
            startActivityForResult(intent, 42)
        } catch (_: Exception) {
            toast("التعرف الصوتي مش متاح على الجهاز ده")
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == 42 && resultCode == RESULT_OK) {
            val said = data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)
                ?.firstOrNull()
            if (!said.isNullOrBlank()) {
                input.setText(said)
                input.setSelection(said.length)
            }
        }
        if (resultCode == RESULT_OK && requestCode == 43) {
            val uri = data?.data
            if (uri != null) {
                // Real attach: the file's text goes into the composer so
                // the agent actually receives it with the next message.
                io.execute {
                    val text = try {
                        contentResolver.openInputStream(uri)?.bufferedReader()
                            ?.use { it.readText().take(8000) }
                    } catch (_: Exception) { null }
                    runOnUiThread {
                        if (text.isNullOrBlank()) {
                            toast("مش قادر أقرأ الملف ده كنص")
                        } else {
                            input.setText("حلّل الملف ده وقولي أهم ما فيه:\n" + text)
                            input.setSelection(input.text.length)
                            toast("اترفق محتوى الملف، ابعته لما تجهز")
                        }
                    }
                }
            }
        }
        if (resultCode == RESULT_OK && requestCode == 45) {
            val uri = data?.data
            var name = ""
            if (uri != null) {
                try {
                    contentResolver.query(uri, null, null, null, null)?.use { c ->
                        if (c.moveToFirst()) {
                            val idx = c.getColumnIndex(
                                android.provider.ContactsContract.Contacts.DISPLAY_NAME)
                            if (idx >= 0) name = c.getString(idx) ?: ""
                        }
                    }
                } catch (_: Exception) { }
            }
            input.setText("جهة الاتصال اللي اخترتها: $name — ")
            input.setSelection(input.text.length)
        }
    }

    private fun addBubble(role: String, text: String): TextView {
        val mine = role == "user"
        val bubble = TextView(this).apply {
            this.text = sanitizeUiText(text)
            textSize = 16.5f
            setTextColor(Color.WHITE)
            setTextIsSelectable(true)
            background = rounded(if (mine) MUSTARD else DARK, 26)
            setPadding(dp(16), dp(12), dp(16), dp(12))
            maxWidth = (resources.displayMetrics.widthPixels * 0.84).toInt()
        }
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = if (mine) Gravity.START else Gravity.END
            setPadding(0, dp(4), 0, dp(4))
            addView(bubble)
        }
        messagesBox.addView(row)
        scroll.post { scroll.fullScroll(View.FOCUS_DOWN) }
        return bubble
    }

    /** Tool execution steps card, gold-edged, under the reply. */
    private fun addStepsCard(steps: JSONArray?) {
        if (steps == null || steps.length() == 0) return
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.rgb(20, 18, 10), 20, Color.rgb(120, 96, 24))
            setPadding(dp(14), dp(10), dp(14), dp(10))
            layoutParams = LinearLayout.LayoutParams(-1, -2)
                .apply { setMargins(0, dp(4), 0, dp(6)) }
        }
        card.addView(TextView(this).apply {
            text = "⚙️ خطوات التنفيذ"
            textSize = 14f
            setTextColor(GOLD_LIGHT)
            typeface = Typeface.DEFAULT_BOLD
        })
        for (i in 0 until steps.length()) {
            val s = steps.optJSONObject(i) ?: continue
            val mark = when (s.optString("status")) {
                "done" -> "✅"; "error" -> "❌"; else -> "⏳"
            }
            card.addView(TextView(this).apply {
                text = "$mark ${sanitizeUiText(s.optString("summary"))}"
                textSize = 14f
                setTextColor(Color.rgb(235, 230, 215))
                setPadding(0, dp(5), 0, 0)
            })
            val out = s.optString("output").trim()
            val fileMatch = Regex("FILE:([^\\n]+)").find(out)
            val fname = fileMatch?.groupValues?.get(1)?.trim().orEmpty()
            if (fileMatch != null) {
                card.addView(Button(this).apply {
                    text = "⬇️ فتح / تحميل ${sanitizeUiText(fname)}"
                    textSize = 14f
                    setTextColor(Color.WHITE)
                    background = rounded(MUSTARD, 16)
                    layoutParams = LinearLayout.LayoutParams(-1, -2)
                        .apply { setMargins(0, dp(6), 0, dp(2)) }
                    setOnClickListener {
                        startActivity(Intent(Intent.ACTION_VIEW,
                            Uri.parse("$server/agent/file?name=" +
                                Uri.encode(fname))))
                    }
                })
            }
            if (out.contains("SOURCES:")) {
                card.addView(TextView(this).apply {
                    text = "🔗 المصادر:\n" +
                        sanitizeUiText(out.substringAfter("SOURCES:").trim())
                    textSize = 12.5f
                    setTextColor(GOLD_LIGHT)
                    setTextIsSelectable(true)
                    setPadding(dp(8), dp(4), dp(8), dp(4))
                })
            }
            if (fileMatch != null) {
                // A file step carries machine lines: FILE:, verified=true,
                // path: C:\... The path is stripped by sanitizeUiText, so the
                // card used to read "path: " with nothing after it. Say what
                // happened in one line and leave the machine text out.
                val sizeMatch = Regex("(\\d+)\\s*bytes").find(out)
                val sizeText = sizeMatch?.groupValues?.get(1)
                    ?.let { "$it بايت" }.orEmpty()
                val verified = out.contains("verified=true")
                card.addView(TextView(this).apply {
                    text = "تم إنشاء $fname" +
                        (if (sizeText.isNotEmpty()) " ($sizeText)" else "") +
                        (if (verified) " والتحقق منه" else "")
                    textSize = 12.5f
                    setTextColor(Color.rgb(170, 165, 150))
                    setTextIsSelectable(true)
                    setPadding(dp(8), dp(2), dp(8), dp(4))
                })
            } else if (out.isNotEmpty()) card.addView(TextView(this).apply {
                text = sanitizeUiText(out.take(700))
                textSize = 12f
                setTextColor(Color.rgb(170, 165, 150))
                setTextIsSelectable(true)
                setPadding(dp(8), dp(2), dp(8), dp(4))
            })
        }
        messagesBox.addView(card)
        scroll.post { scroll.fullScroll(View.FOCUS_DOWN) }
    }

    /**
     * Approval card. Level C: one explicit tap. Level D (irreversible
     * delete / payment / sensitive): a visually distinct red card with
     * a plain-Arabic risk explanation and TWO steps — "أنا موافق
     * صراحة" first, then a separate final confirmation. Rejecting at
     * any step stops execution. Only the final step sends
     * explicit_approved=true (with confirm_level="D") to the backend.
     */
    private fun addApprovalCard(approval: JSONObject, why: String) {
        val id = approval.optString("id")
        // A decision already made (even in an earlier session) never
        // shows its card again.
        if (isApprovalDecided(id, prefs.getString(KEY_DECIDED_APPROVALS, "") ?: ""))
            return
        val explicit = isExplicitApproval(
            approval.optString("level"), approval.optBoolean("requires_explicit"))
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = if (explicit)
                rounded(Color.rgb(46, 10, 10), 22, Color.rgb(220, 60, 50))
            else rounded(Color.rgb(34, 24, 6), 22, GOLD)
            setPadding(dp(16), dp(13), dp(16), dp(13))
            layoutParams = LinearLayout.LayoutParams(-1, -2)
                .apply { setMargins(0, dp(5), 0, dp(7)) }
        }
        card.addView(TextView(this).apply {
            text = if (explicit)
                "⛔ موافقة صريحة منفصلة — إجراء لا يمكن التراجع عنه"
            else "⚠️ محتاج موافقتك قبل التنفيذ"
            textSize = 16f
            setTextColor(if (explicit) Color.rgb(255, 150, 140) else GOLD_LIGHT)
            typeface = Typeface.DEFAULT_BOLD
        })
        if (explicit) card.addView(TextView(this).apply {
            text = "ده إجراء خطير: حذف نهائي أو دفع أو حاجة حساسة، " +
                "ومش هينفع نرجع فيه بعد التنفيذ. اقرأ التفاصيل كويس، " +
                "وموافقتك هنا منفصلة عن أي موافقة عادية."
            textSize = 14.5f
            setTextColor(Color.rgb(255, 215, 210))
            setPadding(0, dp(6), 0, 0)
        })
        card.addView(TextView(this).apply {
            text = sanitizeUiText(approval.optString("summary")) +
                if (why.isNotBlank()) "\n" + sanitizeUiText(why) else ""
            textSize = 15f
            setTextColor(Color.WHITE)
            setPadding(0, dp(6), 0, dp(10))
        })
        val status = TextView(this).apply {
            textSize = 13.5f
            setTextColor(Color.rgb(255, 190, 180))
            visibility = View.GONE
            setPadding(0, 0, 0, dp(8))
        }
        card.addView(status)
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        val approveBtn = Button(this).apply {
            text = if (explicit) "أنا موافق صراحة" else "✅ وافق ونفّذ"
            setTextColor(Color.WHITE)
            background = rounded(
                if (explicit) Color.rgb(150, 35, 28) else MUSTARD, 20)
            layoutParams = LinearLayout.LayoutParams(0, -2, 1f)
                .apply { setMargins(dp(4), 0, dp(4), 0) }
        }
        val rejectBtn = Button(this).apply {
            text = "⛔ ارفض ووقّف"
            setTextColor(Color.WHITE)
            background = rounded(Color.rgb(70, 70, 78), 20)
            layoutParams = LinearLayout.LayoutParams(0, -2, 1f)
                .apply { setMargins(dp(4), 0, dp(4), 0) }
        }
        var armed = false
        var decided = false
        fun finish(approved: Boolean, explicitFlag: Boolean) {
            if (decided) return  // no double tap, ever
            decided = true
            approveBtn.isEnabled = false; rejectBtn.isEnabled = false
            approveBtn.setOnClickListener(null)
            rejectBtn.setOnClickListener(null)
            if (id.isNotBlank()) prefs.edit().putString(
                KEY_DECIDED_APPROVALS,
                withApprovalDecided(
                    prefs.getString(KEY_DECIDED_APPROVALS, "") ?: "", id)).apply()
            // Card disappears for good once decided.
            messagesBox.removeView(card)
            decideApproval(id, approved = approved, explicit = explicitFlag)
        }
        approveBtn.setOnClickListener {
            if (decided) return@setOnClickListener
            if (explicit && !armed) {
                // Step 1 of 2: arm only, nothing is sent yet.
                armed = true
                status.text = "خطوة أخيرة: دوس «تأكيد نهائي» عشان يتنفذ، " +
                    "أو «ارفض ووقّف» عشان يتلغي خالص."
                status.visibility = View.VISIBLE
                approveBtn.text = "⛔ تأكيد نهائي: نفّذ"
                approveBtn.background =
                    rounded(Color.rgb(200, 40, 30), 20)
            } else {
                finish(approved = true, explicitFlag = explicit)
            }
        }
        rejectBtn.setOnClickListener {
            finish(approved = false, explicitFlag = false)
        }
        row.addView(approveBtn); row.addView(rejectBtn)
        card.addView(row)
        messagesBox.addView(card)
        scroll.post { scroll.fullScroll(View.FOCUS_DOWN) }
    }

    // ---------- history (small, local, window only) ----------

    private fun loadHistory() {
        try {
            val arr = JSONArray(prefs.getString(KEY_HISTORY, "[]"))
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                history.add(o.getString("role") to o.getString("text"))
            }
        } catch (_: Exception) { history.clear() }
    }

    private fun saveHistory() {
        val arr = JSONArray()
        history.takeLast(60).forEach { (role, text) ->
            arr.put(JSONObject().put("role", role).put("text", text.take(6000)))
        }
        prefs.edit().putString(KEY_HISTORY, arr.toString()).apply()
    }

    private fun newChat() {
        if (busy) return
        history.clear(); saveHistory()
        messagesBox.removeAllViews()
        addBubble("assistant", "محادثة جديدة  🦚 اكتب طلبك وهنفّذ.")
    }

    // ---------- real sections from the agent backend ----------

    private lateinit var sectionPanel: LinearLayout
    private lateinit var sectionTitle: TextView
    private lateinit var sectionBody: LinearLayout

    private fun toggleSection(section: String?) {
        if (!::sectionPanel.isInitialized) return
        sectionPanel.visibility = if (section == null) View.GONE else View.VISIBLE
    }

    private fun buildSection(): LinearLayout {
        val panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(BLACK)
            setPadding(dp(18), dp(20), dp(18), dp(14))
            visibility = View.GONE
        }
        val head = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        head.addView(circleButton("→", 48) { toggleSection(null) })
        sectionTitle = TextView(this).apply {
            textSize = 23f
            setTextColor(Color.WHITE)
            typeface = Typeface.DEFAULT_BOLD
            setPadding(dp(10), 0, 0, 0)
        }
        head.addView(sectionTitle)
        panel.addView(head)
        sectionBody = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, dp(12), 0, 0)
        }
        panel.addView(ScrollView(this).apply { addView(sectionBody) },
            LinearLayout.LayoutParams(-1, 0, 1f))
        return panel
    }

    private fun sectionCard(title: String, detail: String,
                            actionLabel: String? = null,
                            action: (() -> Unit)? = null) {
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(DARK, 20)
            setPadding(dp(15), dp(12), dp(15), dp(12))
            layoutParams = LinearLayout.LayoutParams(-1, -2)
                .apply { setMargins(0, dp(5), 0, dp(5)) }
        }
        card.addView(TextView(this).apply {
            text = sanitizeUiText(title)
            textSize = 16f
            setTextColor(Color.WHITE)
            typeface = Typeface.DEFAULT_BOLD
        })
        if (detail.isNotBlank()) card.addView(TextView(this).apply {
            text = sanitizeUiText(detail)
            textSize = 14f
            setTextColor(Color.rgb(205, 205, 215))
            setPadding(0, dp(5), 0, 0)
        })
        if (actionLabel != null && action != null) {
            card.addView(Button(this).apply {
                text = sanitizeUiText(actionLabel)
                textSize = 14.5f
                setTextColor(Color.WHITE)
                background = rounded(MUSTARD, 16)
                layoutParams = LinearLayout.LayoutParams(-1, -2)
                    .apply { setMargins(0, dp(9), 0, 0) }
                setOnClickListener { action() }
            })
        }
        sectionBody.addView(card)
    }

    private fun openSection(section: String) {
        toggleDrawer(false)
        toggleSection(section)
        sectionTitle.text = when (section) {
            "feed" -> "📰 الموجز"
            "ideas" -> "💡 الأفكار"
            "goals" -> "✅ الأهداف"
            "library" -> "🗂 المكتبة"
            "tasks" -> "🧩 المهام"
            "integrations" -> "🔌 التكاملات"
            else -> "🧾 سجل النشاط"
        }
        sectionBody.removeAllViews()
        sectionCard("بيحمّل…", "")
        if (section == "tasks") { openTasks(); return }
        if (section == "integrations") { openIntegrations(); return }
        io.execute {
            try {
                val o = JSONObject(httpGet("$server/app/$section", 15_000))
                val items = o.optJSONArray("items") ?: JSONArray()
                runOnUiThread {
                    sectionBody.removeAllViews()
                    if (section == "goals") {
                        sectionCard("هدف جديد", "اكتب هدفك واحفظه",
                            "➕ إضافة هدف") { addGoalDialog() }
                    }
                    if (items.length() == 0) {
                        sectionCard("فاضي لسه",
                            "مفيش محتوى هنا دلوقتي، هيظهر لما يبقى فيه شغل أو ملفات أو أهداف.")
                    }
                    for (i in 0 until items.length()) {
                        val item = items.optJSONObject(i)
                        if (item == null) {
                            sectionCard(items.optString(i), "")
                            continue
                        }
                        when (section) {
                            "feed" -> sectionCard(
                                item.optString("kind") + ": " + item.optString("title"),
                                item.optString("detail"))
                            "ideas" -> sectionCard(item.optString("title"),
                                item.optString("detail"), "▶ تنفيذ الفكرة") {
                                toggleSection(null)
                                sendText(item.optString("prompt"))
                            }
                            "goals" -> sectionCard(
                                (if (item.optBoolean("done")) "✅ " else "🎯 ") +
                                    item.optString("title"),
                                item.optString("detail"),
                                if (item.optBoolean("done")) "إرجاع كهدف نشط"
                                else "تعليم كمنجز") {
                                goalAction(item.optString("id"))
                            }
                            "library" -> sectionCard(item.optString("name"),
                                "الحجم: ${item.optLong("size")} بايت",
                                "⬇️ فتح / تحميل") {
                                startActivity(Intent(Intent.ACTION_VIEW,
                                    Uri.parse("$server/agent/file?name=" +
                                        Uri.encode(item.optString("name")))))
                            }
                            else -> sectionCard(item.optString("title"),
                                item.optString("detail"))
                        }
                    }
                }
            } catch (_: Exception) {
                runOnUiThread {
                    sectionBody.removeAllViews()
                    sectionCard("مش متصل", "جرّب تاني بعد شوية.")
                }
            }
        }
    }

    private fun addGoalDialog() {
        val field = EditText(this).apply { hint = "هدفك ايه؟" }
        AlertDialog.Builder(this)
            .setTitle("هدف جديد")
            .setView(field)
            .setPositiveButton("حفظ") { _, _ ->
                val title = field.text.toString().trim()
                if (title.isNotEmpty()) io.execute {
                    try {
                        httpPost("$server/app/goals", JSONObject()
                            .put("action", "add").put("title", title)
                            .toString(), 15_000)
                        runOnUiThread { openSection("goals") }
                    } catch (_: Exception) {
                        runOnUiThread { toast("مش قادر أحفظ الهدف دلوقتي") }
                    }
                }
            }
            .setNegativeButton("إلغاء", null)
            .show()
    }

    private fun goalAction(id: String) {
        io.execute {
            try {
                httpPost("$server/app/goals", JSONObject()
                    .put("action", "toggle").put("id", id).toString(), 15_000)
                runOnUiThread { openSection("goals") }
            } catch (_: Exception) {
                runOnUiThread { toast("مش قادر أحدّث الهدف دلوقتي") }
            }
        }
    }

    /**
     * Tasks: real state only — scheduled tasks and complex-project
     * tasks, split active/past, with pause/resume where the backend
     * supports it, plus the emergency stop-all / resume.
     */
    private fun openTasks() {
        io.execute {
            val status = try {
                JSONObject(httpGet("$server/agent/status", 10_000))
            } catch (_: Exception) { null }
            val scheduled = try {
                JSONObject(httpGet("$server/scheduler/tasks", 10_000))
                    .optJSONArray("tasks") ?: JSONArray()
            } catch (_: Exception) { JSONArray() }
            val eco = try {
                JSONObject(httpGet("$server/eco/status", 10_000))
                    .optJSONArray("eco_tasks") ?: JSONArray()
            } catch (_: Exception) { JSONArray() }
            runOnUiThread {
                sectionBody.removeAllViews()
                if (status == null && scheduled.length() == 0 &&
                    eco.length() == 0) {
                    sectionCard("مش متصل", "جرّب تاني بعد شوية.")
                    return@runOnUiThread
                }
                val stopped = status?.optBoolean("stopped") == true
                sectionCard(
                    if (stopped) "⛔ كل الوكلاء واقفين" else "✅ الوكلاء شغالين",
                    if (stopped) "مفيش مهام جديدة هتتنفذ لحد ما تستأنف."
                    else "تقدر توقف كل حاجة فورًا في أي وقت.",
                    if (stopped) "▶ استئناف الكل" else "⛔ إيقاف الكل فورًا") {
                    agentStopResume(stopped)
                }
                val active = mutableListOf<JSONObject>()
                val past = mutableListOf<JSONObject>()
                for (i in 0 until scheduled.length()) {
                    val t = scheduled.optJSONObject(i) ?: continue
                    if (t.optBoolean("enabled")) active.add(t) else past.add(t)
                }
                val ecoActive = mutableListOf<JSONObject>()
                val ecoPast = mutableListOf<JSONObject>()
                for (i in 0 until eco.length()) {
                    val t = eco.optJSONObject(i) ?: continue
                    if (t.optString("status") in
                        listOf("done", "error", "failed")) ecoPast.add(t)
                    else ecoActive.add(t)
                }
                if (active.isNotEmpty() || ecoActive.isNotEmpty())
                    sectionCard(
                        "🟢 مهام نشطة (${active.size + ecoActive.size})", "")
                active.forEach { t ->
                    sectionCard("⏰ " + t.optString("name").ifBlank { "مهمة مجدولة" },
                        "الحالة: " + taskStatusAr(t.optString("status")) +
                            " — اتنفذت ${t.optInt("run_count")} مرة",
                        "⏸ إيقاف مؤقت") { schedulerEnable(t.optString("id"), false) }
                }
                ecoActive.forEach { t ->
                    sectionCard("🏗 " + t.optString("goal").take(120),
                        "الحالة: " + taskStatusAr(t.optString("status")),
                        if (t.optString("project_id").isNotBlank())
                            "▶ استئناف المهمة" else null) {
                        ecoResume(t.optString("id"))
                    }
                }
                if (past.isNotEmpty() || ecoPast.isNotEmpty())
                    sectionCard(
                        "🕘 مهام سابقة (${past.size + ecoPast.size})", "")
                past.forEach { t ->
                    sectionCard("⏰ " + t.optString("name").ifBlank { "مهمة مجدولة" },
                        "الحالة: " + taskStatusAr(t.optString("status")) +
                            " — اتنفذت ${t.optInt("run_count")} مرة",
                        "▶ استئناف") { schedulerEnable(t.optString("id"), true) }
                }
                ecoPast.forEach { t ->
                    sectionCard("🏗 " + t.optString("goal").take(120),
                        "الحالة: " + taskStatusAr(t.optString("status")))
                }
            }
        }
    }

    private fun agentStopResume(currentlyStopped: Boolean) {
        io.execute {
            try {
                httpPost(
                    if (currentlyStopped) "$server/agent/resume"
                    else "$server/agent/stop-all",
                    JSONObject().toString(), 15_000)
                runOnUiThread {
                    toast(if (currentlyStopped) "استؤنف الشغل"
                          else "اتوقف كل حاجة فورًا")
                    openSection("tasks")
                }
            } catch (_: Exception) {
                runOnUiThread { toast("مش قادر أنفّذ دلوقتي، جرّب تاني") }
            }
        }
    }

    private fun schedulerEnable(id: String, enabled: Boolean) {
        io.execute {
            try {
                httpPost("$server/scheduler/enable",
                    JSONObject().put("id", id).put("enabled", enabled)
                        .toString(), 15_000)
                runOnUiThread { openSection("tasks") }
            } catch (_: Exception) {
                runOnUiThread { toast("مش قادر أحدّث المهمة دلوقتي") }
            }
        }
    }

    private fun ecoResume(id: String) {
        toast("المهمة بتستأنف، هتاخد وقتها…")
        io.execute {
            try {
                httpPost("$server/eco/resume",
                    JSONObject().put("id", id).toString(), 7_200_000)
                runOnUiThread { toast("المهمة خلّصت مرحلتها"); openSection("tasks") }
            } catch (_: Exception) {
                runOnUiThread { toast("المهمة وقفت، شوف حالتها في المهام") }
            }
        }
    }

    /**
     * Integrations: real status only (مربوط / يحتاج إعداد), never any
     * secret. Defensive: tries the documented app endpoint, then the
     * agent one; if neither answers, says so honestly and shows no
     * invented list.
     */
    private fun openIntegrations() {
        io.execute {
            var items: JSONArray? = null
            for (path in listOf("/app/integrations", "/agent/integrations")) {
                try {
                    val (code, body) = httpGetWithCode("$server$path", 10_000)
                    if (code in 200..299) {
                        val o = JSONObject(body)
                        items = o.optJSONArray("integrations")
                            ?: o.optJSONArray("items") ?: JSONArray()
                        break
                    }
                } catch (_: Exception) { }
            }
            val found = items
            runOnUiThread {
                sectionBody.removeAllViews()
                if (found == null) {
                    sectionCard("حالة التكاملات مش متاحة دلوقتي",
                        "مش قادر أجيب الحالة الحقيقية، فمش هعرض قائمة " +
                            "مش مؤكدة. جرّب تاني بعد شوية.")
                    return@runOnUiThread
                }
                if (found.length() == 0) {
                    sectionCard("مفيش تكاملات معرّفة لسه", "")
                    return@runOnUiThread
                }
                for (i in 0 until found.length()) {
                    val item = found.optJSONObject(i) ?: continue
                    // Whitelist display fields only: name/status/detail.
                    // Anything secret-shaped from the backend is dropped.
                    val id = item.optString("id")
                    val name = item.optString("name_ar")
                        .ifBlank { item.optString("name") }
                        .ifBlank { id }
                    val detail = item.optString("status_detail_ar")
                        .ifBlank { item.optString("detail") }
                        .ifBlank { item.optString("setup_hint") }
                    val google = id in setOf("gmail", "calendar", "drive")
                    val needsSetup =
                        item.optString("status") == "setup_required"
                    sectionCard(
                        integrationStatusAr(item.optString("status")) +
                            " — " + name,
                        detail,
                        if (google && needsSetup) "🔗 اربط Google"
                        else null) {
                        if (google && needsSetup) connectGoogle()
                    }
                }
                sectionCard("تسجيل الدخول بنفسك",
                    "أي تكامل يحتاج إعداد، تسجيل دخوله بيتم بنفسك " +
                        "ومش هنطلب منك كلمة سر أو كود في الشات أبدًا.")
            }
        }
    }

    /**
     * Google linking: the backend opens Google's official consent
     * page in a browser (the callback must land there);
     * the owner approves personally. No password/code/token is
     * ever typed in the app or chat.
     */
    private fun connectGoogle() {
        toast("بنجهز شاشة موافقة Google…")
        io.execute {
            val msg = try {
                val body = httpPost(
                    "$server/integrations/google/start",
                    "{\"open_browser\":true}", 20_000)
                JSONObject(body).optString("detail_ar")
                    .ifBlank { "وافق بنفسك على شاشة Google الرسمية" }
            } catch (e: Exception) {
                // 409 setup_required carries the one remaining step.
                val raw = e.message ?: ""
                val json = raw.substringAfter(": ", "")
                try {
                    JSONObject(json).optString("detail_ar")
                        .ifBlank { "الربط لسه محتاج إعداد Google الأول" }
                } catch (_: Exception) {
                    "الربط لسه محتاج إعداد Google الأول"
                }
            }
            runOnUiThread {
                toast(msg)
                openIntegrations()
            }
        }
    }

    // ---------- interface settings: general only, no internals ----------

    private lateinit var settingsPanel: View
    private lateinit var settingsStatus: TextView
    private lateinit var approvalModeView: TextView
    private lateinit var notifView: TextView

    private fun toggleSettings(open: Boolean) {
        if (!::settingsPanel.isInitialized) return
        settingsPanel.visibility = if (open) View.VISIBLE else View.GONE
        if (open) refreshSettings()
    }

    private fun refreshSettings() {
        val mode = prefs.getString(KEY_APPROVAL, "sensitive")
        approvalModeView.text = if (mode == "always")
            "الوضع الحالي: اسألني قبل كل تنفيذ"
        else "الوضع الحالي: اسألني قبل الأوامر الحساسة بس"
        notifView.text = if (Build.VERSION.SDK_INT < 33 ||
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) ==
            PackageManager.PERMISSION_GRANTED)
            "الإشعارات: مفعّلة" else "الإشعارات: مش مفعّلة"
        settingsStatus.text = "بيتحقق…"
        io.execute {
            val text = try {
                val o = JSONObject(httpGet("$server/health", 8_000))
                val loaded = o.optBoolean("gemma_loaded", false)
                if (o.optBoolean("ok", false) && loaded)
                    "متصل ✅"
                else "متصل، بيجهّز…"
            } catch (_: Exception) { "غير متصل ❌" }
            runOnUiThread { settingsStatus.text = text }
        }
    }

    private fun buildSettings(): View {
        val panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(BLACK)
            setPadding(dp(20), dp(22), dp(20), dp(16))
        }
        val head = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        head.addView(circleButton("→", 48) { toggleSettings(false) })
        head.addView(TextView(this).apply {
            text = "⚙️ إعدادات الواجهة"
            textSize = 23f
            setTextColor(Color.WHITE)
            typeface = Typeface.DEFAULT_BOLD
            setPadding(dp(10), 0, 0, 0)
        })
        panel.addView(head)
        panel.addView(TextView(this).apply {
            text = "🦚 Peacock Mythos 4.5"
            textSize = 15f
            setTextColor(GOLD_LIGHT)
            setPadding(0, dp(8), 0, dp(14))
        })

        fun card(title: String): LinearLayout {
            val c = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = rounded(DARK, 22)
                setPadding(dp(16), dp(13), dp(16), dp(13))
                layoutParams = LinearLayout.LayoutParams(-1, -2)
                    .apply { setMargins(0, dp(5), 0, dp(5)) }
            }
            c.addView(TextView(this).apply {
                text = title
                textSize = 16.5f
                setTextColor(Color.WHITE)
                typeface = Typeface.DEFAULT_BOLD
            })
            panel.addView(c)
            return c
        }
        fun action(parent: LinearLayout, label: String, gold: Boolean = false,
                   onClick: () -> Unit) {
            parent.addView(Button(this).apply {
                text = label
                textSize = 15f
                setTextColor(Color.WHITE)
                background = rounded(if (gold) MUSTARD else Color.rgb(58, 58, 66), 18)
                layoutParams = LinearLayout.LayoutParams(-1, -2)
                    .apply { setMargins(0, dp(8), 0, 0) }
                setOnClickListener { onClick() }
            })
        }

        val conn = card("الحالة")
        settingsStatus = TextView(this).apply {
            text = "بيتحقق…"
            textSize = 15f
            setTextColor(Color.rgb(220, 220, 228))
            setPadding(0, dp(6), 0, 0)
        }
        conn.addView(settingsStatus)
        action(conn, "تحديث الحالة", true) { refreshSettings(); checkHealth() }

        val notif = card("الإشعارات")
        notif.addView(TextView(this).apply {
            text = "إشعار على الموبايل لما تتم كتابة آمنة، أو مهمة " +
                "تخلص، أو مهمة تفشل، أو إجراء يحتاج موافقتك. " +
                "كل حدث بيوصلك مرة واحدة بس."
            textSize = 13.5f
            setTextColor(Color.rgb(190, 190, 200))
            setPadding(0, dp(6), 0, 0)
        })
        notifView = TextView(this).apply {
            textSize = 15f
            setTextColor(Color.rgb(220, 220, 228))
            setPadding(0, dp(6), 0, 0)
        }
        notif.addView(notifView)
        action(notif, "تفعيل الإشعارات") {
            if (Build.VERSION.SDK_INT >= 33 &&
                checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) !=
                PackageManager.PERMISSION_GRANTED) {
                // Android 13+ runtime permission first; opening system
                // settings at the same time would bury this dialog.
                requestPermissions(
                    arrayOf(Manifest.permission.POST_NOTIFICATIONS), 7)
            } else {
                try {
                    startActivity(Intent(
                        android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                        .putExtra(android.provider.Settings.EXTRA_APP_PACKAGE,
                            packageName))
                } catch (_: Exception) { }
            }
        }

        val appr = card("الموافقة على التنفيذ")
        approvalModeView = TextView(this).apply {
            textSize = 15f
            setTextColor(Color.rgb(220, 220, 228))
            setPadding(0, dp(6), 0, 0)
        }
        appr.addView(approvalModeView)
        action(appr, "اسألني قبل الأوامر الحساسة بس") {
            prefs.edit().putString(KEY_APPROVAL, "sensitive").apply()
            refreshSettings()
        }
        action(appr, "اسألني قبل كل تنفيذ") {
            prefs.edit().putString(KEY_APPROVAL, "always").apply()
            refreshSettings()
        }

        val perms = card("صلاحيات التليفون")
        perms.addView(TextView(this).apply {
            text = "كل صلاحية لاستخدام واضح بس، وتقدر تقفلها أي وقت من إعدادات أندرويد."
            textSize = 13.5f
            setTextColor(Color.rgb(190, 190, 200))
            setPadding(0, dp(6), 0, 0)
        })
        fun perm(label: String, why: String, permission: String?) {
            perms.addView(TextView(this).apply {
                text = "$label — $why"
                textSize = 14.5f
                setTextColor(Color.rgb(230, 230, 238))
                setPadding(0, dp(10), 0, 0)
            })
            action(perms, "تفعيل $label") {
                val needsRuntime = permission != null &&
                    Build.VERSION.SDK_INT >= 23 &&
                    !(permission == Manifest.permission.POST_NOTIFICATIONS &&
                        Build.VERSION.SDK_INT < 33) &&
                    checkSelfPermission(permission) !=
                        PackageManager.PERMISSION_GRANTED
                if (needsRuntime && permission != null) {
                    requestPermissions(arrayOf(permission), 7)
                } else {
                    try {
                        startActivity(Intent(
                            android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                            Uri.parse("package:$packageName")))
                    } catch (_: Exception) { }
                }
            }
        }
        perm("الإشعارات", "تنبيهك لما مهمة تخلص أو تحتاج موافقتك",
            Manifest.permission.POST_NOTIFICATIONS)
        perm("الميكروفون", "الإملاء الصوتي من زر الميكروفون",
            Manifest.permission.RECORD_AUDIO)
        perm("الموقع", "إرسال موقعك الحالي لما تطلب من زر +",
            Manifest.permission.ACCESS_FINE_LOCATION)
        perm("جهات الاتصال", "اختيار جهة اتصال وإرسالها للوكيل من زر +",
            Manifest.permission.READ_CONTACTS)
        perm("التقويم", "إضافة حدث لما تطلب من زر +",
            Manifest.permission.WRITE_CALENDAR)

        val srv = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(DARK, 18)
            setPadding(dp(16), dp(14), dp(16), dp(14))
        }
        srv.addView(TextView(this).apply {
            text = "🖥 عنوان اللابتوب"
            textSize = 17f
            setTextColor(Color.WHITE)
            typeface = Typeface.DEFAULT_BOLD
        })
        srv.addView(TextView(this).apply {
            text = server
            textSize = 14f
            setTextColor(Color.rgb(170, 170, 180))
            setPadding(0, dp(6), 0, dp(10))
        })
        srv.addView(Button(this).apply {
            text = "تغيير العنوان"
            setTextColor(Color.WHITE)
            background = rounded(DARK, 16)
            setOnClickListener {
                val field = EditText(this@MainActivity).apply {
                    hint = "http://100.x.x.x:8080"
                    inputType = InputType.TYPE_TEXT_VARIATION_URI
                    setText(server)
                }
                AlertDialog.Builder(this@MainActivity)
                    .setTitle("عنوان اللابتوب")
                    .setMessage("العنوان اللي البريدج شغال عليه. لو الـIP اتغير على الشبكة، غيّره هنا.")
                    .setView(field)
                    .setPositiveButton("حفظ") { _, _ ->
                        // normalizeServer fills in http:// and drops a trailing /v1;
                        // an empty field falls back to the default address.
                        val v = normalizeServer(field.text.toString())
                        prefs.edit().putString(KEY_SERVER, v).apply()
                        toast("اتحفظ. بعيد الاتصال.")
                        toggleSettings(true)
                        checkHealth()
                    }
                    .setNegativeButton("إلغاء", null)
                    .show()
            }
        })
        panel.addView(srv, LinearLayout.LayoutParams(-1, -2).apply { setMargins(0, 0, 0, dp(12)) })

        val tok = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(DARK, 18)
            setPadding(dp(16), dp(14), dp(16), dp(14))
        }
        tok.addView(TextView(this).apply {
            text = "🔑 رمز الاتصال"
            textSize = 17f
            setTextColor(Color.WHITE)
            typeface = Typeface.DEFAULT_BOLD
        })
        tok.addView(TextView(this).apply {
            text = if (accessToken().isEmpty())
"مش متسجل. الصق رمز الاتصال هنا، وبعد ما يتسجل التطبيق " +
                    "بيبعته مع كل طلب."
            else "متسجل — التطبيق بيبعته مع كل طلب."
            textSize = 14f
            setTextColor(Color.rgb(170, 170, 180))
            setPadding(0, dp(6), 0, dp(10))
        })
        tok.addView(Button(this).apply {
            text = "إدخال الرمز"
            setTextColor(Color.WHITE)
            background = rounded(GOLD, 16)
            setOnClickListener {
                val field = EditText(this@MainActivity).apply {
                    hint = "الصق الرمز هنا"
                    inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
                }
                AlertDialog.Builder(this@MainActivity)
                    .setTitle("رمز الاتصال")
                    .setView(field)
                    .setPositiveButton("حفظ") { _, _ ->
                        prefs.edit()
                            .putString(KEY_TOKEN, field.text.toString().trim())
                            .apply()
                        toast("اتحفظ الرمز")
                        toggleSettings(true)
                    }
                    .setNegativeButton("إلغاء", null)
                    .show()
            }
        })
        val tokenStatus = TextView(this).apply {
            text = ""
            textSize = 14f
            setTextColor(Color.rgb(200, 200, 120))
            setPadding(0, dp(8), 0, 0)
        }
        tok.addView(tokenStatus)
        tok.addView(Button(this).apply {
            text = "اختبر الرمز"
            setTextColor(Color.WHITE)
            background = rounded(DARK, 16)
            setOnClickListener {
                if (accessToken().isEmpty()) {
                    tokenStatus.text = "مفيش رمز محفوظ."
                    return@setOnClickListener
                }
                io.execute {
                    val msg = try {
                        val code = httpGetWithCode("$server/agent/status", 8_000).first
                        when (code) {
                            200 -> "الرمز مقبول — البريدج بيقبله ✅"
                            401 -> "الرمز مرفوض — البريدج بيطلب رمز تاني ❌"
                            403 -> "مرفوض: الجهاز مش على الشبكة المسموحة"
                            else -> "رد غير متوقع من البريدج: $code"
                        }
                    } catch (_: Exception) {
                        "مش قادر أوصل للبريدج دلوقتي"
                    }
                    runOnUiThread { tokenStatus.text = msg }
                }
            }
        })
        panel.addView(tok, LinearLayout.LayoutParams(-1, -2).apply { setMargins(0, 0, 0, dp(12)) })

        val upd = card("التحديثات")
        action(upd, "فحص التحديثات", true) { checkUpdate(silent = false) }

        val clear = card("سجل الشات")
        action(clear, "مسح سجل الشات المحلي") {
            AlertDialog.Builder(this)
                .setTitle("مسح سجل الشات؟")
                .setMessage("هيتمسح سجل المحادثة من التطبيق ده بس.")
                .setPositiveButton("امسح") { _, _ ->
                    history.clear(); saveHistory()
                    messagesBox.removeAllViews()
                    addBubble("assistant", "اتمسح السجل  🦚 محادثة جديدة.")
                    toast("اتمسح سجل الشات")
                }
                .setNegativeButton("إلغاء", null)
                .show()
        }
        // Deterministic runner: no model in the loop. One command, one result,
        // exactly as typed. Deployments and fixes must not depend on the model
        // deciding to cooperate.
        val tools = card("🛠 تشغيل أمر على اللابتوب")
        tools.addView(TextView(this).apply {
            text = "بينفّذ الأمر زي ما هو، من غير ما الموديل يتدخل."
            textSize = 13f
            setTextColor(Color.rgb(150, 150, 160))
            setPadding(0, dp(4), 0, dp(2))
        })
        action(tools, "اكتب أمر وشغّله", gold = true) {
            val field = EditText(this).apply {
                hint = "powershell -NoProfile -Command ..."
                setTextColor(Color.WHITE)
                setHintTextColor(Color.rgb(140, 140, 150))
                setSingleLine(false)
                minLines = 2
            }
            AlertDialog.Builder(this)
                .setTitle("تشغيل أمر على اللابتوب")
                .setView(field)
                .setPositiveButton("شغّل") { _, _ ->
                    val cmd = field.text.toString().trim()
                    if (cmd.isEmpty()) {
                        toast("اكتب الأمر الأول")
                    } else {
                        io.execute {
                            val out = try {
                                val body = JSONObject().put("command", cmd)
                                    .put("approved", true).toString()
                                val r = httpPost("$server/eco/tool", body, 300_000)
                                val o = JSONObject(r)
                                val text = o.optString("stdout")
                                    .ifBlank { o.optString("reply") }
                                    .ifBlank { o.toString() }
                                "تم ✅\n" + text.take(1500)
                            } catch (e: Exception) {
                                "فشل: " + (e.message ?: e.javaClass.simpleName)
                            }
                            runOnUiThread {
                                addBubble("assistant", sanitizeUiText(out))
                                toggleSettings(false)
                            }
                        }
                    }
                }
                .setNegativeButton("إلغاء", null)
                .show()
        }
        panel.addView(View(this), LinearLayout.LayoutParams(-1, 0, 1f))
        panel.addView(TextView(this).apply {
            text = "كل حاجة بتتدار تلقائيًا، وانت بس اطلب ووافق على الحساس."
            textSize = 13f
            setTextColor(Color.rgb(150, 150, 160))
            gravity = Gravity.CENTER
        })
        // Whole settings page scrolls, so every card (including phone
        // permissions) is reachable on small screens.
        return ScrollView(this).apply {
            setBackgroundColor(BLACK)
            isFillViewport = true
            visibility = View.GONE
            addView(panel)
        }
    }

    // ---------- real phone notifications from backend events ----------

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT < 26) return
        val channel = NotificationChannel(
            CHANNEL_EVENTS, "إشعارات Peacock",
            NotificationManager.IMPORTANCE_DEFAULT).apply {
            description = "كتابة آمنة، إكمال أو فشل مهمة، وطلبات موافقة"
        }
        (getSystemService(Context.NOTIFICATION_SERVICE)
            as NotificationManager).createNotificationChannel(channel)
    }

    /**
     * Lightweight polling of GET /agent/events while the app process
     * is alive. Defensive by design: a 404 (endpoint not deployed
     * yet) or any error only backs off quietly — it never crashes,
     * never spams, and each event id notifies at most once (seen ids
     * persist across restarts). The first successful poll seeds the
     * seen set without notifying, so old events don't flood in.
     */
    private fun startEventPolling() {
        if (eventsRunning) return
        eventsRunning = true
        eventsThread = Thread {
            var delayMs = 5_000L
            while (eventsRunning) {
                try { Thread.sleep(delayMs) }
                catch (_: InterruptedException) { break }
                if (!eventsRunning) break
                delayMs = pollEventsOnce()
            }
        }.apply { isDaemon = true; start() }
    }

    /** Returns the delay before the next poll. */
    @Synchronized
    private fun pollEventsOnce(): Long {
        val cursor = prefs.getString(KEY_EVENTS_CURSOR, "") ?: ""
        val url = "$server/agent/events?limit=30" +
            if (cursor.isNotBlank()) "&since=" + Uri.encode(cursor) else ""
        val (code, body) = try {
            httpGetWithCode(url, 10_000)
        } catch (_: Exception) { return 120_000L }
        if (code == 404) return 600_000L  // not deployed yet: quiet backoff
        if (code !in 200..299) return 120_000L
        val events = try {
            val trimmed = body.trim()
            if (trimmed.startsWith("[")) JSONArray(trimmed)
            else {
                val o = JSONObject(trimmed)
                o.optJSONArray("events") ?: o.optJSONArray("items")
                    ?: JSONArray()
            }
        } catch (_: Exception) { return 120_000L }

        val seeded = prefs.getBoolean(KEY_EVENTS_SEEDED, false)
        val seen = mutableSetOf<String>()
        try {
            val arr = JSONArray(prefs.getString(KEY_SEEN_EVENTS, "[]"))
            for (i in 0 until arr.length()) seen.add(arr.optString(i))
        } catch (_: Exception) { }
        var newestCursor = cursor
        for (i in 0 until events.length()) {
            val e = events.optJSONObject(i) ?: continue
            val key = eventKey(
                e.optString("id").ifBlank { e.optString("event_id") },
                e.optString("type").ifBlank { e.optString("kind") },
                e.optString("title"),
                e.optString("ts").ifBlank { e.optString("created_at") })
            val stamp = e.optString("ts")
                .ifBlank { e.optString("created_at") }
            if (stamp > newestCursor) newestCursor = stamp
            if (key in seen) continue
            seen.add(key)
            if (!seeded) continue
            val heading = eventHeading(
                e.optString("type").ifBlank { e.optString("kind") },
                e.optString("severity")) ?: continue
            val title = sanitizeUiText(e.optString("title"))
            val detail = sanitizeUiText(
                e.optString("body").ifBlank {
                    e.optString("detail").ifBlank { e.optString("message") }
                })
            notifyEvent(heading, listOf(title, detail)
                .filter { it.isNotBlank() }.joinToString("\n"), key)
        }
        val capped = JSONArray()
        seen.toList().takeLast(300).forEach { capped.put(it) }
        prefs.edit()
            .putString(KEY_SEEN_EVENTS, capped.toString())
            .putBoolean(KEY_EVENTS_SEEDED, true)
            .putString(KEY_EVENTS_CURSOR, newestCursor)
            .apply()
        return 45_000L
    }

    private fun notifyEvent(heading: String, body: String, key: String) {
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED) return
        try {
            val intent = Intent(this, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or
                    Intent.FLAG_ACTIVITY_CLEAR_TOP
            }
            val pending = PendingIntent.getActivity(
                this, key.hashCode(), intent,
                PendingIntent.FLAG_UPDATE_CURRENT or
                    PendingIntent.FLAG_IMMUTABLE)
            @Suppress("DEPRECATION")
            val builder = if (Build.VERSION.SDK_INT >= 26)
                Notification.Builder(this, CHANNEL_EVENTS)
            else Notification.Builder(this)
            val notification = builder
                .setSmallIcon(android.R.drawable.stat_notify_chat)
                .setContentTitle(heading)
                .setContentText(body.take(140))
                .setStyle(Notification.BigTextStyle().bigText(body.take(600)))
                .setContentIntent(pending)
                .setAutoCancel(true)
                .build()
            (getSystemService(Context.NOTIFICATION_SERVICE)
                as NotificationManager)
                .notify(key.hashCode(), notification)
        } catch (_: Exception) { }
    }

    // ---------- network ----------

    private fun checkHealth() {
        io.execute {
            val text = try {
                val o = JSONObject(httpGet("$server/health", 8_000))
                val loaded = o.optBoolean("gemma_loaded", false)
                val running = o.optJSONObject("queue")?.optBoolean("running", false) == true
                // owner_mode is the laptop's own switch: it runs his orders
                // without asking. Show it, so he can see at a glance that the
                // direct-execution mode he asked for is the one answering.
                val owner = o.optBoolean("owner_mode", false)
                when {
                    !o.optBoolean("ok", false) -> "⚠️ فيه مشكلة، جرّب تاني"
                    !loaded -> "بيجهّز…"
                    running -> "بينفّذ دلوقتي"
                    owner -> "متصل وجاهز · تنفيذ مباشر"
                    else -> "متصل وجاهز"
                }
            } catch (_: Exception) {
                "غير متصل دلوقتي"
            }
            runOnUiThread { statusView.text = text }
        }
    }

    private fun send() {
        val text = input.text.toString().trim()
        if (text.isEmpty()) return
        input.setText("")
        sendText(text)
    }

    private fun sendText(text: String) {
        if (busy) { toast("استنى الرد الحالي يخلص "); return }
        busy = true
        sendButton.isEnabled = false
        history.add("user" to text)
        addBubble("user", text)
        saveHistory()
        if (ecoMode) { ecoMode = false; runEcosystem(text) } else runAgent()
    }

    /** Poll a chat job until it is done. Shared by the send path and by a
     *  resume after the app was killed mid-job. */
    private fun awaitChatJob(job: String): JSONObject? {
        val deadline = System.currentTimeMillis() + 25 * 60 * 1000
        while (System.currentTimeMillis() < deadline) {
            Thread.sleep(2_500)
            try {
                val st = JSONObject(httpGet("$server/agent/chat?id=" + job, 25_000))
                if (st.optString("status") == "done") {
                    return st.optJSONObject("result") ?: JSONObject().put("reply", "")
                }
            } catch (e: Exception) {
                android.util.Log.i("PeacockChat", "poll failed: " + e)
            }
        }
        return null
    }

    /** A job started before the app died: pick it up instead of losing it. */
    private fun resumePendingJob() {
        val job = prefs.getString(KEY_PENDING_JOB, "") ?: ""
        if (job.isBlank() || busy) return
        android.util.Log.i("PeacockChat", "resuming job " + job)
        busy = true
        sendButton.isEnabled = false
        val bubble = addBubble("assistant", "بيفكر… (استكمال)")
        io.execute {
            val result = awaitChatJob(job)
            prefs.edit().remove(KEY_PENDING_JOB).apply()
            var reply = ""
            if (result == null) {
                reply = "الطلب اللي فات خد وقت أطول من المعتاد. جرّب تسألني النتيجة."
                runOnUiThread { bubble.text = reply }
            } else {
                reply = renderAgentResult(result, bubble)
            }
            finishBusy(reply)
        }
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

    /** Agent chat: the model decides tools and executes them;
     *  sensitive actions come back as an approval card. */
    private fun runAgent() {
        // The answer can take 30-50s on his laptop, so the bubble counts the
        // seconds from the first frame: a still "thinking" looks hung.
        val bubble = addBubble("assistant", "بيفكر… 0ث")
        val startedAt = System.currentTimeMillis()
        val ticker = object : Runnable {
            override fun run() {
                if (!busy) return
                val secs = ((System.currentTimeMillis() - startedAt) / 1000).toInt()
                bubble.text = "بيفكر… " + secs + "ث"
                mainHandler.postDelayed(this, 1000)
            }
        }
        mainHandler.post(ticker)
        io.execute {
            var reply = ""
            try {
                val messages = JSONArray()
                history.takeLast(16).forEach { (role, text) ->
                    messages.put(JSONObject().put("role", role).put("content", text))
                }
                // Async chat: a real reply can take 100+ seconds, and a
                // quick tunnel gives up long before that, which showed up as
                // "HTTP 502". Start the job, then poll until it is done.
                android.util.Log.i("PeacockChat", "POST " + server + "/agent/chat?async=1")
                val startBody = httpPost("$server/agent/chat?async=1",
                    JSONObject().put("messages", messages)
                        .put("approval_mode",
                            prefs.getString(KEY_APPROVAL, "sensitive"))
                        .toString(), 30_000)
                val startJson = JSONObject(startBody)
                val job = startJson.optString("job")
                var resultJson: JSONObject? = null
                if (job.isEmpty()) {
                    // Old backend, or a deterministic answer: use it as is.
                    resultJson = startJson
                } else {
                    // Remember the job before waiting: if Android kills the app
                    // while the model is thinking, the answer must not be lost.
                    prefs.edit().putString(KEY_PENDING_JOB, job).apply()
                    resultJson = awaitChatJob(job)
                    prefs.edit().remove(KEY_PENDING_JOB).apply()
                }
                if (resultJson == null) throw RuntimeException("chat job timed out")
                reply = renderAgentResult(resultJson, bubble)
            } catch (e: Exception) {
                android.util.Log.i("PeacockChat", "send failed: " + e)
                reply = "مش متصل دلوقتي. جرّب تاني بعد شوية."
                runOnUiThread { bubble.text = reply }
            }
            finishBusy(reply)
        }
    }

    private fun decideApproval(id: String, approved: Boolean,
                               explicit: Boolean = false) {
        // Never drop a decision: the single-thread io queue runs it
        // after any in-flight work instead of losing the tap.
        busy = true
        sendButton.isEnabled = false
        val bubble = addBubble("assistant",
            if (approved) "تمام، بينفّذ…" else "تمام، بوقف التنفيذ…")
        io.execute {
            var reply = ""
            try {
                val payload = JSONObject().put("id", id)
                    .put("approved", approved)
                if (approved && explicit) {
                    // Level D: separate explicit approval, as the
                    // backend consent engine expects.
                    payload.put("explicit_approved", true)
                    payload.put("confirm_level", "D")
                }
                val body = httpPost("$server/agent/approve",
                    payload.toString(), 1_800_000)
                reply = renderAgentResult(JSONObject(body), bubble)
            } catch (_: Exception) {
                reply = "مش متصل عشان أكمل القرار. جرّب تاني."
                runOnUiThread { bubble.text = reply }
            }
            finishBusy(reply)
        }
    }

    private fun renderAgentResult(o: JSONObject, bubble: TextView): String {
        // Fall back AFTER sanitising, not before: sanitizeUiText strips URLs
        // and paths, so a reply that was only a URL or a path became an empty
        // bubble under a green step card, which reads as a freeze. A step
        // card with no words under it is never an acceptable outcome.
        val raw = o.optString("reply")
        val clean = sanitizeUiText(raw)
        val reply = clean.ifBlank { "مفيش رد من الأداة. جرّب تاني." }
        val steps = o.optJSONArray("steps")
        val approval = o.optJSONObject("approval")
        runOnUiThread {
            bubble.text = reply
            addStepsCard(steps)
            if (approval != null) addApprovalCard(approval, approval.optString("why"))
        }
        return reply
    }

    /** Complex project: the ecosystem plans/executes/tests. */
    private fun runEcosystem(goal: String) {
        val bubble = addBubble("assistant", "المنظومة بدأت: تخطيط وتنفيذ واختبار ومراجعة…")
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
                                bubble.text = sanitizeUiText(
                                    "المنظومة شغالة… عدّى $mins دقيقة" +
                                    if (progress.isNotBlank() && progress != "{}")
                                        "\nالتقدم: $progress" else "")
                            }
                        } catch (_: InterruptedException) { return@Thread }
                        catch (_: Exception) { }
                    }
                }
                poller.isDaemon = true
                poller.start()
                try {
                    val payload = JSONObject().put("goal", goal)
                        .put("force_complex", true).put("max_slices", 6)
                    val body = httpPost("$server/eco/run", payload.toString(), 7_200_000)
                    val task = JSONObject(body).optJSONObject("task")
                    val summary = task?.optString("summary")?.trim().orEmpty()
                    val status = task?.optString("status").orEmpty()
                    finalText = when {
                        summary.isNotBlank() -> summary
                        status == "done" -> "المنظومة خلّصت من غير ملخص."
                        else -> "المنظومة وقفت بحالة: $status — تقدر تكملها."
                    }
                } finally { poller.interrupt() }
            } catch (_: Exception) {
                finalText = "مش متصل دلوقتي. جرّب تاني بعد شوية."
            }
            runOnUiThread { bubble.text = sanitizeUiText(finalText) }
            finishBusy(finalText)
        }
    }

    /** ينزّل الـAPK بنفسه ويسلّمه لشاشة التثبيت لما يخلص.
     *  قبل كده كان بيفتح متصفح ويقفل، والمستخدم يفضل يدور على الملف. */
    private fun downloadUpdate(url: String) {
        try {
            val dm = getSystemService(Context.DOWNLOAD_SERVICE) as android.app.DownloadManager
            val req = android.app.DownloadManager.Request(Uri.parse(url)).apply {
                setTitle("Peacock Mythos")
                setMimeType("application/vnd.android.package-archive")
                setNotificationVisibility(
                    android.app.DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                setDestinationInExternalFilesDir(this@MainActivity,
                    android.os.Environment.DIRECTORY_DOWNLOADS, "peacock-mythos-update.apk")
            }
            val id = dm.enqueue(req)
            val receiver = object : android.content.BroadcastReceiver() {
                override fun onReceive(ctx: Context?, intent: Intent?) {
                    if (intent?.getLongExtra(
                            android.app.DownloadManager.EXTRA_DOWNLOAD_ID, -1L) != id) return
                    try { unregisterReceiver(this) } catch (_: Exception) { }
                    val uri = dm.getUriForDownloadedFile(id)
                    if (uri == null) {
                        toast("التنزيل وقف. افتح الرابط في المتصفح لو حصل تاني.")
                        return
                    }
                    try {
                        startActivity(Intent(Intent.ACTION_VIEW).apply {
                            setDataAndType(uri, "application/vnd.android.package-archive")
                            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or
                                Intent.FLAG_ACTIVITY_NEW_TASK)
                        })
                    } catch (_: Exception) {
                        toast("التنزيل خلص. افتح الملف من مجلد التنزيلات.")
                    }
                }
            }
            val filter = android.content.IntentFilter(
                android.app.DownloadManager.ACTION_DOWNLOAD_COMPLETE)
            if (Build.VERSION.SDK_INT >= 33)
                registerReceiver(receiver, filter, Context.RECEIVER_EXPORTED)
            else
                registerReceiver(receiver, filter)
            toast("بيتنزّل… شاشة التثبيت هتفتح لوحدها لما يخلص")
        } catch (e: Exception) {
            // Silently falling back to a browser hid a real reason: some
            // devices have no DownloadManager at all. Say which it is.
            val why = e.message ?: e.javaClass.simpleName
            android.util.Log.w("PeacockUpdate", "in-app download failed: $why")
            try {
                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                toast("التنزيل من التطبيق مش متاح هنا ($why). فتحت الرابط في المتصفح.")
            } catch (_: Exception) {
                toast("مش قادر أفتح رابط التحديث")
            }
        }
    }

    // ---------- updates: same GitHub Releases path ----------

    private fun checkUpdate(silent: Boolean) {
        io.execute {
            try {
                val body = httpGet(
                    "https://api.github.com/repos/otc5552/Peacock-Mythos-App/releases?per_page=10",
                    10_000)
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
                            bestTag = tag; bestCode = code
                            bestUrl = asset.optString("browser_download_url")
                        }
                    }
                }
                val current = packageManager.getPackageInfo(packageName, 0)
                    .longVersionCode.toInt()
                val skipped = prefs.getString(KEY_SKIPPED_UPDATE, "") ?: ""
                if (bestTag != null && bestCode > current && bestUrl != null
                    && bestTag != skipped) {
                    val url = bestUrl
                    runOnUiThread {
                        AlertDialog.Builder(this)
                            .setTitle("في تحديث جديد")
                            .setMessage("إصدار $bestTag جاهز. هينزل في التنزيلات، وأول ما يخلص هيفتحلك شاشة التثبيت — توافق عليها زي أي تحديث، وبيتثبت فوق النسخة الحالية من غير حذف.")
                            .setPositiveButton("تنزيل") { _, _ -> downloadUpdate(url) }
                            .setNegativeButton("بعدين") { _, _ ->
                                // "بعدين" means later, not "ask me again the
                                // next time the app resumes".
                                prefs.edit()
                                    .putString(KEY_SKIPPED_UPDATE, bestTag)
                                    .apply()
                            }
                            .show()
                    }
                } else if (!silent) {
                    runOnUiThread { toast("انت على أحدث إصدار") }
                }
            } catch (_: Exception) {
                if (!silent) runOnUiThread { toast("مش قادر أفحص التحديثات دلوقتي") }
            }
        }
    }

    // ---------- tiny HTTP helpers ----------

    /** Access token, when one has been entered. Sent as X-Peacock-Token;
     *  empty means no token header is sent. */
    private fun accessToken(): String =
        (prefs.getString(KEY_TOKEN, "") ?: "").trim()

    private fun applyAuth(conn: HttpURLConnection) {
        val token = accessToken()
        if (token.isNotEmpty()) conn.setRequestProperty("X-Peacock-Token", token)
    }

    private fun open(url: String, readTimeoutMs: Int): HttpURLConnection =
        (URL(url).openConnection() as HttpURLConnection).apply {
            connectTimeout = 10_000
            readTimeout = readTimeoutMs
            requestMethod = "POST"
            doOutput = true
            setRequestProperty("Content-Type", "application/json; charset=utf-8")
            setRequestProperty("Authorization", "Bearer peacock-frontend")
            applyAuth(this)
        }

    private fun httpGet(url: String, timeoutMs: Int): String {
        val conn = (URL(url).openConnection() as HttpURLConnection).apply {
            connectTimeout = 8_000
            readTimeout = timeoutMs
            applyAuth(this)
        }
        if (conn.responseCode !in 200..299)
            throw RuntimeException("HTTP ${conn.responseCode}")
        return conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
    }

    /** GET that reports the status code instead of throwing on 4xx,
     *  so optional endpoints (events/integrations) can 404 quietly. */
    private fun httpGetWithCode(url: String, timeoutMs: Int): Pair<Int, String> {
        val conn = (URL(url).openConnection() as HttpURLConnection).apply {
            connectTimeout = 8_000
            readTimeout = timeoutMs
            applyAuth(this)
        }
        val code = conn.responseCode
        val stream = if (code in 200..299) conn.inputStream else conn.errorStream
        val body = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }
            ?: ""
        return code to body
    }

    private fun httpPost(url: String, json: String, readTimeoutMs: Int): String {
        val conn = open(url, readTimeoutMs)
        conn.outputStream.use { it.write(json.toByteArray(Charsets.UTF_8)) }
        val stream = if (conn.responseCode in 200..299) conn.inputStream else conn.errorStream
        val body = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } ?: ""
        if (conn.responseCode !in 200..299)
            throw RuntimeException("HTTP ${conn.responseCode}: $body")
        return body
    }

    companion object {
        private const val KEY_SERVER = "server"
        private const val KEY_HISTORY = "history"
        private const val KEY_SKIPPED_UPDATE = "update_skipped_tag"
        private const val KEY_APPROVAL = "approval_mode"
        private const val KEY_TOKEN = "access_token"
        private const val KEY_PENDING_PROMPT = "pending_prompt"
        private const val KEY_PENDING_JOB = "pending_job"
        private const val KEY_NOTIF_ASKED = "notif_asked"
        private const val KEY_SEEN_EVENTS = "seen_events"
        private const val KEY_EVENTS_SEEDED = "events_seeded"
        private const val KEY_EVENTS_CURSOR = "events_cursor"
        private const val KEY_DECIDED_APPROVALS = "decided_approvals"
        private const val CHANNEL_EVENTS = "peacock_events"
        const val DEFAULT_SERVER = "http://100.111.86.87:8080"
        private val BLACK = Color.rgb(5, 5, 5)
        private val DARK = Color.rgb(38, 38, 38)
        private val MUSTARD = Color.rgb(176, 132, 10)
        private val GOLD = Color.rgb(212, 160, 32)
        private val GOLD_LIGHT = Color.rgb(240, 200, 90)

        fun normalizeServer(raw: String): String {
            var s = raw.trim().trimEnd('/')
            if (s.isEmpty()) return DEFAULT_SERVER
            if (!s.startsWith("http://") && !s.startsWith("https://")) s = "http://$s"
            if (s.endsWith("/v1")) s = s.removeSuffix("/v1")
            return s
        }

        /** Kept for the existing unit tests. */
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
                fun textOf(obj: JSONObject?): String? =
                    if (obj == null || obj.isNull("content")) null
                    else obj.optString("content").takeIf { it.isNotEmpty() }
                textOf(delta) ?: textOf(choice.optJSONObject("message"))
            } catch (_: Exception) { null }
        }

        /** True when this approval id was already decided once. */
        fun isApprovalDecided(id: String, decidedCsv: String): Boolean =
            id.isNotBlank() && decidedCsv.split(",").contains(id)

        /** Append an id to the decided set, capped, no duplicates. */
        fun withApprovalDecided(decidedCsv: String, id: String): String {
            if (id.isBlank() || isApprovalDecided(id, decidedCsv))
                return decidedCsv
            val ids = decidedCsv.split(",").filter { it.isNotBlank() } + id
            return ids.takeLast(200).joinToString(",")
        }

        /** Level D needs the separate explicit two-step card. */
        fun isExplicitApproval(level: String, requiresExplicit: Boolean): Boolean =
            requiresExplicit || level.trim().uppercase() == "D"

        /**
         * Arabic notification heading for a backend event, or null
         * for events that should not notify (unknown/internal).
         * Covers safe writes (B), task completion, task failure and
         * approval requests.
         */
        fun eventHeading(type: String, severity: String): String? {
            val t = type.trim().lowercase()
            return when {
                t.contains("approval") -> "⚠️ محتاج موافقتك"
                t.contains("write") -> "✍️ كتابة آمنة تمت"
                t.endsWith("_done") || t.contains("completed") ||
                    t.contains("finished") || t == "success" ->
                    "✅ مهمة اكتملت"
                t.contains("error") || t.contains("failed") ||
                    t == "failure" ->
                    "❌ مهمة فشلت"
                t.endsWith("_blocked") -> "⚠️ مهمة وقفت ومحتاجة قرارك"
                severity == "error" -> "❌ حصلت مشكلة في مهمة"
                severity == "success" -> "✅ مهمة اكتملت"
                else -> null
            }
        }

        /** Stable dedup key for one event. */
        fun eventKey(id: String, type: String, title: String, ts: String): String =
            if (id.isNotBlank()) "id:$id"
            else "h:" + listOf(type, title, ts).joinToString("|").hashCode()

        /** Real integration status in Arabic; never invents "connected". */
        fun integrationStatusAr(status: String): String =
            when (status.trim().lowercase()) {
                "connected", "ready", "ok", "active", "linked" -> "✅ مربوط"
                "setup_required", "needs_setup", "not_connected",
                "disconnected", "pending_setup" -> "⚠️ يحتاج إعداد"
                "error", "failed" -> "❌ فيه مشكلة"
                else -> "❔ الحالة غير معروفة"
            }

        fun taskStatusAr(status: String): String =
            when (status.trim().lowercase()) {
                "active" -> "نشطة"
                "running" -> "شغالة دلوقتي"
                "done", "completed" -> "اكتملت"
                "error", "failed" -> "فشلت"
                "disabled", "paused", "stopped" -> "واقفة"
                "blocked" -> "وقفت ومحتاجة قرارك"
                "pending", "queued" -> "في الانتظار"
                "" -> "غير معروفة"
                else -> sanitizeUiText(status)
            }

        /**
         * Strip internal wording from anything shown to the user:
         * host/device words, Windows paths and bare addresses never
         * reach the UI, notifications or section cards.
         */
        fun sanitizeUiText(raw: String): String {
            var t = raw
            // A small model sometimes leaks its own control tokens into the
            // answer (<|channel>thought<channel|>...). That is not an answer,
            // and it used to reach the screen as a wall of noise.
            if (t.contains("<|channel") || t.contains("<channel|")) {
                return "الرد اتقطع من الموديل. ابعت الطلب تاني."
            }
            t = t.replace(Regex("[A-Za-z]:\\\\[^\\s'\"]+"), "")
            t = t.replace(Regex("https?://[^\\s]+"), "")
            t = t.replace(Regex("\\b\\d{1,3}(\\.\\d{1,3}){3}(:\\d+)?\\b"), "")
            t = t.replace(
                Regex("(?i)\\b(laptops?|servers?|localhost|backend)\\b"),
                "Peacock")
            // Longest Arabic forms first so no tail survives.
            for (word in listOf(
                    "اللابتوبات", "اللابتوب", "لابتوبات", "لابتوب",
                    "اللاب توب", "لاب توب", "السيرفرات", "سيرفرات",
                    "السيرفر", "سيرفر", "الخوادم", "الخادم", "خوادم")) {
                t = t.replace(word, "Peacock")
            }
            t = t.replace("على اللاب", "").replace("اللاب", "Peacock")
            // Standalone لاب only, never inside another Arabic word.
            t = t.replace(
                Regex("(?<![\\u0600-\\u06FF])لاب(?![\\u0600-\\u06FF])"),
                "Peacock")
            return t.replace(Regex("[ \\t]{2,}"), " ").trim()
        }

        fun versionCodeOf(tag: String): Int? {
            val parts = tag.removePrefix("v").split(".")
            if (parts.size != 3 || parts[0] != "1" || parts[1] != "0") return null
            val run = parts[2].toIntOrNull() ?: return null
            return 1000 + run
        }
    }
}
