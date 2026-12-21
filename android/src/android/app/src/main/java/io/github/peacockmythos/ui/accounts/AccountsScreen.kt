package io.github.peacockmythos.ui.accounts

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.openminis.app.laptop.LaptopEngine
import com.openminis.app.laptop.LaptopResult
import kotlinx.coroutines.launch
import org.json.JSONObject

/**
 * The user's own accounts, set here and kept on his laptop.
 *
 * Nothing on this screen is a secret coming back: a saved credential is shown as "موجود" plus a
 * masked label, and the only other thing the screen will say is what a real read answered - or
 * the provider's own error when it did not work.
 */
object AccountsRoute {
    const val ROUTE = "accounts"
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AccountsScreen(onBack: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val client = remember { LaptopEngine.client(context) }

    var gmailAddress by remember { mutableStateOf("") }
    var gmailPassword by remember { mutableStateOf("") }
    var githubToken by remember { mutableStateOf("") }
    var gmailStatus by remember { mutableStateOf("") }
    var githubStatus by remember { mutableStateOf("") }
    var browserLine by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf("") }
    // one tap: GitHub's device flow
    var deviceCode by remember { mutableStateOf("") }
    var userCode by remember { mutableStateOf("") }
    var needsClientId by remember { mutableStateOf(false) }
    var clientIdText by remember { mutableStateOf("") }

    fun applyStatus(body: JSONObject) {
        val list = body.optJSONArray("connections")
        if (list != null) {
            for (i in 0 until list.length()) {
                val item = list.getJSONObject(i)
                val present = item.optBoolean("present")
                val label = item.optString("label")
                val line = if (present) "متوصل" + (if (label.isNotBlank()) " · $label" else "")
                else "مش متوصل"
                when (item.optString("name")) {
                    "gmail" -> gmailStatus = line
                    "github" -> githubStatus = line
                }
            }
        }
        body.optJSONObject("browser")?.let { b ->
            val present = b.optBoolean("present")
            val signedIn = b.optBoolean("signed_in")
            browserLine = when {
                !present -> "البروفايل لسه ما اتفتحش. أول مرة تفتح البراوزر، سجّل دخولك بإيدك وهو بيتحفظ."
                signedIn -> "البروفايل موجود وفيه تسجيل دخول محفوظ على اللاب."
                else -> "البروفايل موجود، ولسه مفيش تسجيل دخول."
            }
        }
    }

    LaunchedEffect(Unit) {
        val c = client ?: run { gmailStatus = "اللاب مش متوصل"; githubStatus = ""; return@LaunchedEffect }
        when (val r = c.accounts()) {
            is LaptopResult.Ok -> applyStatus(r.body)
            is LaptopResult.Failed -> gmailStatus = r.message
        }
    }

    fun save(name: String, values: Map<String, String>, setter: (String) -> Unit) {
        val c = client ?: run { setter("اللاب مش متوصل"); return }
        if (values.values.all { it.isBlank() }) {
            setter("اكتب الحاجة الأول")
            return
        }
        busy = name
        scope.launch {
            when (val r = c.saveAccount(name, values)) {
                is LaptopResult.Ok -> {
                    applyStatus(r.body)
                    setter("اتحفظ على اللاب. دوس تجربة عشان نتأكد إنه شغال.")
                }
                is LaptopResult.Failed -> setter(r.message)
            }
            busy = ""
        }
    }

    fun test(name: String, setter: (String) -> Unit) {
        val c = client ?: run { setter("اللاب مش متوصل"); return }
        busy = name
        scope.launch {
            when (val r = c.testAccount(name)) {
                is LaptopResult.Ok -> {
                    val ok = r.body.optBoolean("ok")
                    setter(
                        if (ok) "شغال: " + r.body.optString("detail")
                        else "مش شغال: " + r.body.optString("error")
                    )
                }
                is LaptopResult.Failed -> setter(r.message)
            }
            busy = ""
        }
    }

    fun startGithubLink() {
        val c = client ?: run { githubStatus = "اللاب مش متوصل"; return }
        busy = "github"
        scope.launch {
            when (val r = c.githubDeviceStart()) {
                is LaptopResult.Ok -> {
                    if (r.body.optBoolean("needs_client_id")) {
                        needsClientId = true
                        githubStatus = "محتاج Client ID مرة واحدة. اعمل OAuth App على GitHub، " +
                            "فعّل Device Flow، والصق الـ Client ID هنا (مش سر)."
                    } else if (!r.body.optBoolean("ok")) {
                        githubStatus = "مش شغال: " + r.body.optString("error")
                    } else {
                        deviceCode = r.body.optString("device_code")
                        userCode = r.body.optString("user_code")
                        val interval = r.body.optInt("interval", 5).coerceAtLeast(5)
                        val uri = r.body.optString("verification_uri", "https://github.com/login/device")
                        githubStatus = "افتح $uri واكتب الكود: $userCode"
                        runCatching {
                            context.startActivity(
                                android.content.Intent(
                                    android.content.Intent.ACTION_VIEW,
                                    android.net.Uri.parse(uri),
                                ).addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK),
                            )
                        }
                        // poll until GitHub says yes, the code expires, or we give up
                        var waited = 0
                        while (waited < 15 * 60 / 1000 && deviceCode.isNotBlank()) {
                            kotlinx.coroutines.delay(interval * 1000L)
                            waited += interval
                            when (val p = c.githubDevicePoll(deviceCode)) {
                                is LaptopResult.Ok -> {
                                    if (p.body.optBoolean("ok")) {
                                        githubStatus = "شغال: " + p.body.optString("detail")
                                        deviceCode = ""
                                        userCode = ""
                                        c.accounts().let { a ->
                                            if (a is LaptopResult.Ok) applyStatus(a.body)
                                        }
                                        break
                                    }
                                    if (!p.body.optBoolean("pending")) {
                                        githubStatus = "مش شغال: " + p.body.optString("error")
                                        deviceCode = ""
                                        break
                                    }
                                }
                                is LaptopResult.Failed -> {
                                    githubStatus = p.message
                                    break
                                }
                            }
                        }
                    }
                }
                is LaptopResult.Failed -> githubStatus = r.message
            }
            busy = ""
        }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("حساباتك") },
                navigationIcon = {
                    IconButton(onClick = onBack) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "رجوع")
                    }
                },
            )
        },
    ) { pad ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(pad)
                .padding(horizontal = 16.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Spacer(Modifier.height(4.dp))
            Text(
                text = "البيانات دي بتتحفظ مشفّرة على اللاب بتاعك، ومش بترجع تظهر على الشاشة تاني. " +
                    "التطبيق بيقول بس إنها موجودة، ولو الفحص نجح.",
                fontSize = 13.sp,
                lineHeight = 19.sp,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )

            // ---- Gmail ----
            Text("Gmail", fontSize = 16.sp, fontWeight = FontWeight.Medium)
            OutlinedTextField(
                value = gmailAddress,
                onValueChange = { gmailAddress = it.trim() },
                label = { Text("عنوان الجيميل") },
                singleLine = true,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email),
                modifier = Modifier.fillMaxWidth(),
            )
            OutlinedTextField(
                value = gmailPassword,
                onValueChange = { gmailPassword = it },
                label = { Text("باسورد التطبيق (مش باسورد الحساب)") },
                singleLine = true,
                visualTransformation = PasswordVisualTransformation(),
                modifier = Modifier.fillMaxWidth(),
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(
                    onClick = {
                        save(
                            "gmail",
                            mapOf("GMAIL_ADDRESS" to gmailAddress, "GMAIL_PASSWORD" to gmailPassword),
                        ) { gmailStatus = it }
                    },
                    enabled = busy.isBlank(),
                ) { Text("احفظ") }
                OutlinedButton(onClick = { test("gmail") { gmailStatus = it } }, enabled = busy.isBlank()) {
                    Text("تجربة")
                }
            }
            if (gmailStatus.isNotBlank()) {
                Text(gmailStatus, fontSize = 13.sp, lineHeight = 19.sp)
            }

            Spacer(Modifier.height(6.dp))

            // ---- GitHub ----
            Text("GitHub", fontSize = 16.sp, fontWeight = FontWeight.Medium)
            Button(
                onClick = { startGithubLink() },
                enabled = busy.isBlank(),
                modifier = Modifier.fillMaxWidth(),
            ) { Text(if (busy == "github") "بيستنى موافقتك…" else "اربط جيت هب") }
            if (needsClientId) {
                OutlinedTextField(
                    value = clientIdText,
                    onValueChange = { clientIdText = it.trim() },
                    label = { Text("Client ID (من OAuth App بتاعتك)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedButton(
                    onClick = {
                        val c = client ?: return@OutlinedButton
                        scope.launch {
                            when (val r = c.saveGithubClientId(clientIdText)) {
                                is LaptopResult.Ok -> {
                                    needsClientId = false
                                    githubStatus = "اتحفظ. دوس «اربط جيت هب» تاني."
                                }
                                is LaptopResult.Failed -> githubStatus = r.message
                            }
                        }
                    },
                    enabled = busy.isBlank() && clientIdText.isNotBlank(),
                ) { Text("احفظ الـ Client ID") }
            }
            Text(
                text = "أو الصق توكن بإيدك لو الزر ما اشتغلش:",
                fontSize = 12.sp,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            OutlinedTextField(
                value = githubToken,
                onValueChange = { githubToken = it.trim() },
                label = { Text("توكن GitHub (صلاحية repo)") },
                singleLine = true,
                visualTransformation = PasswordVisualTransformation(),
                modifier = Modifier.fillMaxWidth(),
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(
                    onClick = { save("github", mapOf("GITHUB_TOKEN" to githubToken)) { githubStatus = it } },
                    enabled = busy.isBlank(),
                ) { Text("احفظ") }
                OutlinedButton(onClick = { test("github") { githubStatus = it } }, enabled = busy.isBlank()) {
                    Text("تجربة")
                }
            }
            if (githubStatus.isNotBlank()) {
                Text(githubStatus, fontSize = 13.sp, lineHeight = 19.sp)
            }

            Spacer(Modifier.height(6.dp))

            // ---- Browser ----
            Text("البراوزر", fontSize = 16.sp, fontWeight = FontWeight.Medium)
            Text(
                browserLine.ifBlank { "بيتحمّل…" },
                fontSize = 13.sp,
                lineHeight = 19.sp,
            )
            Text(
                text = "البروفايل بتاع البراوزر بيتحفظ على اللاب، فتسجيل الدخول اللي بتعمله بإيدك بيفضل " +
                    "بعد ما تقفل التطبيق.",
                fontSize = 12.sp,
                lineHeight = 18.sp,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )

            Spacer(Modifier.height(10.dp))

            // ---- what this is not ----
            Text(
                text = "مش موجود هنا، وبتصريح: أتمتة واتساب الشخصي أو فيسبوك الشخصي. الحسابات دي " +
                    "بتتقفل لما تتشغل ببوت. لو عايز بوت واتساب، ده رقم بيزنس منفصل على Cloud API " +
                    "الرسمي، وشغل لوحده.",
                fontSize = 12.sp,
                lineHeight = 18.sp,
                color = MaterialTheme.colorScheme.error,
            )
            Spacer(Modifier.height(16.dp))
        }
    }
}
