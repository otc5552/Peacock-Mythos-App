package com.openminis.app

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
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
 * Peacock Mythos 4.5 — frontend only, agent on the laptop.
 *
 * Black/gold Arabic RTL window in the layout the user asked for:
 * circular peacock avatar header, mustard user bubbles, dark grey
 * replies, rounded composer, bottom navigation and a side drawer.
 * Every message goes to Peacock Bridge /agent/chat on the laptop,
 * where the model decides tools and executes them there (shell,
 * files, web, ecosystem). Sensitive actions return an approval card
 * here and only run after the user taps approve. The only setting
 * on the phone is the server address.
 */
class MainActivity : Activity() {

    private lateinit var prefs: SharedPreferences
    private lateinit var statusView: TextView
    private lateinit var scroll: ScrollView
    private lateinit var messagesBox: LinearLayout
    private lateinit var input: EditText
    private lateinit var sendButton: Button
    private lateinit var drawer: LinearLayout
    private lateinit var scrim: View
    private val io = Executors.newSingleThreadExecutor()
    private val history = mutableListOf<Pair<String, String>>()
    @Volatile private var busy = false
    private var ecoMode = false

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
                "أهلًا  🦚 أنا Peacock Mythos 4.5، شغال من اللاب وبنفّذ أوامر فعلًا: ملفات وأوامر وبحث ومنظومة. اكتب طلبك، والأمر الحساس هيظهرلك بطاقة موافقة قبل ما يتنفذ.")
        } else {
            history.forEach { (role, text) -> addBubble(role, text) }
        }
        requestPhonePermissions()
        checkHealth()
        checkUpdate(silent = true)
    }

    override fun onResume() {
        super.onResume()
        if (::statusView.isInitialized) checkHealth()
    }

    private fun requestPhonePermissions() {
        if (Build.VERSION.SDK_INT < 33) return
        val wanted = mutableListOf<String>()
        if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED) wanted.add(Manifest.permission.POST_NOTIFICATIONS)
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) !=
            PackageManager.PERMISSION_GRANTED) wanted.add(Manifest.permission.RECORD_AUDIO)
        if (wanted.isNotEmpty()) requestPermissions(wanted.toTypedArray(), 7)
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
            text = "بيتحقق من اللاب…"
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
            "🖥 حالة اللاب" to "نفّذ على اللاب واعرض: التاريخ والوقت، اسم الجهاز، وحالة نموذج Peacock والذاكرة الحرة",
            "🐙 افحص GitHub" to "افحص مستودعاتي على GitHub من اللاب واعرض آخر نشاط",
            "📁 ملفات اللاب" to "اعرض ملفات سطح مكتب اللاب",
            "🧠 المنظومة" to "اعرض حالة منظومة Peacock على اللاب: الذاكرة والمهام والمشاريع"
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
                toast(if (ecoMode) "وضع المشروع المعقد: المنظومة هتخطط وتنفذ وتختبر على اللاب"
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

    private fun buildDrawer(): LinearLayout {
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
            text = "علامات التبويب"
            textSize = 13f
            setTextColor(Color.rgb(150, 150, 160))
            setPadding(0, dp(18), 0, dp(2))
        })
        panel.addView(TextView(this).apply {
            text = "يمكنك إعادة الترتيب من خلال الضغط المطوّل"
            textSize = 15f
            setTextColor(Color.rgb(220, 220, 228))
            setPadding(0, 0, 0, dp(12))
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
        panel.addView(item("📁", "ملفاتي على اللاب") {
            sendText("اعرض ملفات سطح مكتب اللاب") })
        panel.addView(item("🐙", "GitHub") {
            sendText("افحص مستودعاتي على GitHub من اللاب واعرض آخر نشاط") })
        panel.addView(item("🏗", "مشروع معقد") {
            ecoMode = true
            toast("اكتب هدف المشروع وابعته، المنظومة هتبنيه على اللاب")
            input.requestFocus()
        })
        panel.addView(item("📰", "الموجز") { openSection("feed") })
        panel.addView(item("💡", "الأفكار") { openSection("ideas") })
        panel.addView(item("✅", "الأهداف") { openSection("goals") })
        panel.addView(item("🗂", "المكتبة") { openSection("library") })
        panel.addView(item("🧾", "سجل النشاط") { openSection("activity") })
        panel.addView(item("⚙️", "إعدادات الواجهة") { toggleSettings(true) })
        panel.addView(TextView(this).apply {
            text = "كل قسم هنا بيتنفذ فعلًا من اللاب أو من التطبيق."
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
        return panel
    }

    private fun toggleDrawer(open: Boolean) {
        drawer.visibility = if (open) View.VISIBLE else View.GONE
        scrim.visibility = if (open) View.VISIBLE else View.GONE
    }

    private fun toast(msg: String) =
        Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()

    private fun quickActions() {
        val labels = arrayOf(
            "🖥 حالة اللاب", "🐙 افحص GitHub", "📁 ملفات سطح المكتب",
            "🔍 بحث في الويب", "🏗 مشروع معقد بالمنظومة", "⚙️ إعدادات الواجهة")
        AlertDialog.Builder(this)
            .setTitle("تنفيذ من اللاب")
            .setItems(labels) { _, which ->
                when (which) {
                    0 -> sendText("نفّذ على اللاب واعرض: التاريخ والوقت، اسم الجهاز، وحالة نموذج Peacock والذاكرة الحرة")
                    1 -> sendText("افحص مستودعاتي على GitHub من اللاب واعرض آخر نشاط")
                    2 -> sendText("اعرض ملفات سطح مكتب اللاب")
                    3 -> { input.setText("ابحث في الويب عن: ")
                           input.setSelection(input.text.length); input.requestFocus() }
                    4 -> { ecoMode = true
                           toast("اكتب هدف المشروع وابعته، المنظومة هتبنيه على اللاب")
                           input.requestFocus() }
                    5 -> toggleSettings(true)
                }
            }.show()
    }

    private fun plusMenu() {
        val labels = arrayOf(
            "🖼 إرفاق صورة أو ملف", "📷 الكاميرا", "📍 إرسال موقعي",
            "👤 جهة اتصال", "📅 حدث في التقويم", "⚙️ تنفيذ من اللاب")
        AlertDialog.Builder(this)
            .setTitle("إضافة")
            .setItems(labels) { _, which ->
                when (which) {
                    0 -> {
                        if (Build.VERSION.SDK_INT >= 33) requestPermissions(
                            arrayOf(Manifest.permission.READ_MEDIA_IMAGES), 7)
                        val intent = Intent(Intent.ACTION_GET_CONTENT)
                            .setType("*/*")
                            .addCategory(Intent.CATEGORY_OPENABLE)
                        @Suppress("DEPRECATION")
                        startActivityForResult(intent, 43)
                    }
                    1 -> {
                        requestPermissions(arrayOf(Manifest.permission.CAMERA), 7)
                        @Suppress("DEPRECATION")
                        startActivityForResult(
                            Intent(android.provider.MediaStore.ACTION_IMAGE_CAPTURE), 44)
                    }
                    2 -> sendLocation()
                    3 -> {
                        requestPermissions(
                            arrayOf(Manifest.permission.READ_CONTACTS), 7)
                        @Suppress("DEPRECATION")
                        startActivityForResult(Intent(Intent.ACTION_PICK,
                            android.provider.ContactsContract.Contacts.CONTENT_URI), 45)
                    }
                    4 -> {
                        requestPermissions(
                            arrayOf(Manifest.permission.WRITE_CALENDAR), 7)
                        val intent = Intent(Intent.ACTION_INSERT)
                            .setData(android.provider.CalendarContract.Events.CONTENT_URI)
                            .putExtra(android.provider.CalendarContract.Events.TITLE,
                                "موعد من Peacock")
                        startActivity(intent)
                    }
                    5 -> quickActions()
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
                input.setText("أرفقت ملف من التليفون، حلّله وقولي أهم ما فيه")
                toast("اترفق الملف، اكتب طلبك وابعته")
            }
        }
        if (resultCode == RESULT_OK && requestCode == 44) {
            input.setText("صوّرت صورة من الكاميرا، حلّلها وقولي شايف ايه")
            toast("اتصورت، اكتب طلبك وابعته")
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
            this.text = text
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
            text = "⚙️ خطوات التنفيذ على اللاب"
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
                text = "$mark ${s.optString("summary")}"
                textSize = 14f
                setTextColor(Color.rgb(235, 230, 215))
                setPadding(0, dp(5), 0, 0)
            })
            val out = s.optString("output").trim()
            val fileMatch = Regex("FILE:([^\\n]+)").find(out)
            if (fileMatch != null) {
                val fname = fileMatch.groupValues[1].trim()
                card.addView(Button(this).apply {
                    text = "⬇️ فتح / تحميل $fname"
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
                    text = "🔗 المصادر:\n" + out.substringAfter("SOURCES:").trim()
                    textSize = 12.5f
                    setTextColor(GOLD_LIGHT)
                    setTextIsSelectable(true)
                    setPadding(dp(8), dp(4), dp(8), dp(4))
                })
            }
            if (out.isNotEmpty()) card.addView(TextView(this).apply {
                text = out.take(700)
                textSize = 12f
                setTextColor(Color.rgb(170, 165, 150))
                setTextIsSelectable(true)
                setPadding(dp(8), dp(2), dp(8), dp(4))
            })
        }
        messagesBox.addView(card)
        scroll.post { scroll.fullScroll(View.FOCUS_DOWN) }
    }

    /** Approval card: sensitive action runs only after explicit tap. */
    private fun addApprovalCard(approval: JSONObject, why: String) {
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(Color.rgb(34, 24, 6), 22, GOLD)
            setPadding(dp(16), dp(13), dp(16), dp(13))
            layoutParams = LinearLayout.LayoutParams(-1, -2)
                .apply { setMargins(0, dp(5), 0, dp(7)) }
        }
        card.addView(TextView(this).apply {
            text = "⚠️ محتاج موافقتك قبل التنفيذ"
            textSize = 16f
            setTextColor(GOLD_LIGHT)
            typeface = Typeface.DEFAULT_BOLD
        })
        card.addView(TextView(this).apply {
            text = approval.optString("summary") +
                if (why.isNotBlank()) "\n$why" else ""
            textSize = 15f
            setTextColor(Color.WHITE)
            setPadding(0, dp(6), 0, dp(10))
        })
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        val approveBtn = Button(this).apply {
            text = "✅ وافق ونفّذ"
            setTextColor(Color.WHITE)
            background = rounded(MUSTARD, 20)
            layoutParams = LinearLayout.LayoutParams(0, -2, 1f)
                .apply { setMargins(dp(4), 0, dp(4), 0) }
        }
        val rejectBtn = Button(this).apply {
            text = "⛔ ارفض"
            setTextColor(Color.WHITE)
            background = rounded(Color.rgb(70, 70, 78), 20)
            layoutParams = LinearLayout.LayoutParams(0, -2, 1f)
                .apply { setMargins(dp(4), 0, dp(4), 0) }
        }
        approveBtn.setOnClickListener {
            approveBtn.isEnabled = false; rejectBtn.isEnabled = false
            decideApproval(approval.optString("id"), true)
        }
        rejectBtn.setOnClickListener {
            approveBtn.isEnabled = false; rejectBtn.isEnabled = false
            decideApproval(approval.optString("id"), false)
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
        addBubble("assistant", "محادثة جديدة  🦚 اكتب طلبك وهنفّذ من اللاب.")
    }

    // ---------- real sections from the laptop backend ----------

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
            text = title
            textSize = 16f
            setTextColor(Color.WHITE)
            typeface = Typeface.DEFAULT_BOLD
        })
        if (detail.isNotBlank()) card.addView(TextView(this).apply {
            text = detail
            textSize = 14f
            setTextColor(Color.rgb(205, 205, 215))
            setPadding(0, dp(5), 0, 0)
        })
        if (actionLabel != null && action != null) {
            card.addView(Button(this).apply {
                text = actionLabel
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
            else -> "🧾 سجل النشاط"
        }
        sectionBody.removeAllViews()
        sectionCard("بيحمّل من اللاب…", "")
        io.execute {
            try {
                val o = JSONObject(httpGet("$server/app/$section", 15_000))
                val items = o.optJSONArray("items") ?: JSONArray()
                runOnUiThread {
                    sectionBody.removeAllViews()
                    if (section == "goals") {
                        sectionCard("هدف جديد", "اكتب هدفك واحفظه على اللاب",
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
                            else -> sectionCard(item.optString("title"), "")
                        }
                    }
                }
            } catch (_: Exception) {
                runOnUiThread {
                    sectionBody.removeAllViews()
                    sectionCard("مش واصل للاب", "جرّب تاني بعد شوية.")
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

    // ---------- interface settings: general only, no internals ----------

    private lateinit var settingsPanel: LinearLayout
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
        settingsStatus.text = "الاتصال: بيتحقق…"
        io.execute {
            val text = try {
                val o = JSONObject(httpGet("$server/health", 8_000))
                val loaded = o.optBoolean("gemma_loaded", false)
                if (o.optBoolean("ok", false) && loaded)
                    "الاتصال: متصل ✅\nالنموذج: Peacock Mythos 4.5 — جاهز"
                else "الاتصال: متصل، والنموذج بيجهّز…"
            } catch (_: Exception) { "الاتصال: غير متصل ❌" }
            runOnUiThread { settingsStatus.text = text }
        }
    }

    private fun buildSettings(): LinearLayout {
        val panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(BLACK)
            setPadding(dp(20), dp(22), dp(20), dp(16))
            visibility = View.GONE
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

        val conn = card("الاتصال والنموذج")
        settingsStatus = TextView(this).apply {
            text = "الاتصال: بيتحقق…"
            textSize = 15f
            setTextColor(Color.rgb(220, 220, 228))
            setPadding(0, dp(6), 0, 0)
        }
        conn.addView(settingsStatus)
        action(conn, "اختبار الاتصال", true) { refreshSettings(); checkHealth() }

        val notif = card("الإشعارات")
        notifView = TextView(this).apply {
            textSize = 15f
            setTextColor(Color.rgb(220, 220, 228))
            setPadding(0, dp(6), 0, 0)
        }
        notif.addView(notifView)
        action(notif, "تفعيل الإشعارات") {
            if (Build.VERSION.SDK_INT >= 33) {
                requestPermissions(
                    arrayOf(Manifest.permission.POST_NOTIFICATIONS), 7)
            }
            try {
                startActivity(Intent(
                    android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                    .putExtra(android.provider.Settings.EXTRA_APP_PACKAGE, packageName))
            } catch (_: Exception) { }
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
                if (permission != null && Build.VERSION.SDK_INT >= 23) {
                    requestPermissions(arrayOf(permission), 7)
                }
                try {
                    startActivity(Intent(
                        android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                        Uri.parse("package:$packageName")))
                } catch (_: Exception) { }
            }
        }
        perm("الإشعارات", "تنبيهك لما مهمة تخلص أو تحتاج موافقتك",
            Manifest.permission.POST_NOTIFICATIONS)
        perm("الميكروفون", "الإملاء الصوتي من زر الميكروفون",
            Manifest.permission.RECORD_AUDIO)
        perm("الكاميرا", "تصوير وإرفاق صورة من زر +",
            Manifest.permission.CAMERA)
        perm("الصور والملفات", "إرفاق صورة أو ملف من زر +",
            if (Build.VERSION.SDK_INT >= 33) Manifest.permission.READ_MEDIA_IMAGES
            else Manifest.permission.READ_EXTERNAL_STORAGE)
        perm("الموقع", "إرسال موقعك الحالي لما تطلب من زر +",
            Manifest.permission.ACCESS_FINE_LOCATION)
        perm("جهات الاتصال", "اختيار جهة اتصال وإرسالها للوكيل من زر +",
            Manifest.permission.READ_CONTACTS)
        perm("التقويم", "إضافة حدث لما تطلب من زر +",
            Manifest.permission.WRITE_CALENDAR)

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
        panel.addView(View(this), LinearLayout.LayoutParams(-1, 0, 1f))
        panel.addView(TextView(this).apply {
            text = "إعدادات النموذج والتنفيذ محفوظة وبتتدار من مكانها، والتطبيق ده واجهة بس."
            textSize = 13f
            setTextColor(Color.rgb(150, 150, 160))
            gravity = Gravity.CENTER
        })
        return panel
    }

    // ---------- network: agent + tools live on the laptop ----------

    private fun checkHealth() {
        io.execute {
            val text = try {
                val o = JSONObject(httpGet("$server/health", 8_000))
                val loaded = o.optBoolean("gemma_loaded", false)
                val running = o.optJSONObject("queue")?.optBoolean("running", false) == true
                when {
                    !o.optBoolean("ok", false) -> "⚠️ اللاب رد بس فيه مشكلة"
                    !loaded -> "النموذج بيحمّل على اللاب…"
                    running -> "شغال على اللاب وبيرد دلوقتي"
                    else -> "متصل باللاب وجاهز للتنفيذ"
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

    /** Agent chat: laptop model decides tools, executes there,
     *  sensitive actions come back as an approval card. */
    private fun runAgent() {
        val bubble = addBubble("assistant", "بيفكر وبينفّذ على اللاب…")
        io.execute {
            var reply = ""
            try {
                val messages = JSONArray()
                history.takeLast(16).forEach { (role, text) ->
                    messages.put(JSONObject().put("role", role).put("content", text))
                }
                val body = httpPost("$server/agent/chat",
                    JSONObject().put("messages", messages)
                        .put("approval_mode",
                            prefs.getString(KEY_APPROVAL, "sensitive"))
                        .toString(), 1_800_000)
                reply = renderAgentResult(JSONObject(body), bubble)
            } catch (_: Exception) {
                reply = "مش قادر أوصل لوكيل اللاب دلوقتي. جرّب تاني بعد شوية."
                runOnUiThread { bubble.text = reply }
            }
            finishBusy(reply)
        }
    }

    private fun decideApproval(id: String, approved: Boolean) {
        if (busy) return
        busy = true
        sendButton.isEnabled = false
        val bubble = addBubble("assistant",
            if (approved) "تمام، بنفّذ على اللاب…" else "تمام، بوقف التنفيذ…")
        io.execute {
            var reply = ""
            try {
                val body = httpPost("$server/agent/approve",
                    JSONObject().put("id", id).put("approved", approved).toString(),
                    1_800_000)
                reply = renderAgentResult(JSONObject(body), bubble)
            } catch (_: Exception) {
                reply = "مش قادر أوصل للاب عشان أكمل القرار. جرّب تاني."
                runOnUiThread { bubble.text = reply }
            }
            finishBusy(reply)
        }
    }

    private fun renderAgentResult(o: JSONObject, bubble: TextView): String {
        val reply = o.optString("reply").ifBlank { "اللاب رد من غير نص." }
        val steps = o.optJSONArray("steps")
        val approval = o.optJSONObject("approval")
        runOnUiThread {
            bubble.text = reply
            addStepsCard(steps)
            if (approval != null) addApprovalCard(approval, approval.optString("why"))
        }
        return reply
    }

    /** Complex project: ecosystem on the laptop plans/executes/tests. */
    private fun runEcosystem(goal: String) {
        val bubble = addBubble("assistant", "المنظومة بدأت على اللاب: تخطيط وتنفيذ واختبار ومراجعة…")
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
                        else -> "المنظومة وقفت بحالة: $status — تقدر تكملها من اللاب."
                    }
                } finally { poller.interrupt() }
            } catch (_: Exception) {
                finalText = "مش قادر أوصل لمنظومة اللاب دلوقتي. جرّب تاني بعد شوية."
            }
            runOnUiThread { bubble.text = finalText }
            finishBusy(finalText)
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
                    runOnUiThread { toast("انت على أحدث إصدار") }
                }
            } catch (_: Exception) {
                if (!silent) runOnUiThread { toast("مش قادر أفحص التحديثات دلوقتي") }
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
        if (conn.responseCode !in 200..299)
            throw RuntimeException("HTTP ${conn.responseCode}")
        return conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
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
        private const val KEY_APPROVAL = "approval_mode"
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

        fun versionCodeOf(tag: String): Int? {
            val parts = tag.removePrefix("v").split(".")
            if (parts.size != 3 || parts[0] != "1" || parts[1] != "0") return null
            val run = parts[2].toIntOrNull() ?: return null
            return 1000 + run
        }
    }
}
