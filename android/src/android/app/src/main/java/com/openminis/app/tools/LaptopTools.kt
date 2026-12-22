package com.openminis.app.tools

import android.content.Context
import com.openminis.app.data.model.AgentToolDefinition
import com.openminis.app.data.model.AgentToolParam
import com.openminis.app.laptop.LaptopEngine
import com.openminis.app.laptop.LaptopResult
import io.github.peacockmythos.guard.GateOutcome
import io.github.peacockmythos.guard.GuardKind
import io.github.peacockmythos.guard.RiskAssessment
import io.github.peacockmythos.guard.RiskClass
import io.github.peacockmythos.guard.RiskGate
import org.json.JSONObject

/**
 * The laptop's tools, called from the phone.
 *
 * The phone stays the interface; these two hand the actual work to the machine
 * he already owns: a real shell, and files on a real disk. The browser tool
 * follows the same shape once the desktop bridge serves it.
 *
 * Every failure is returned as a sentence he can act on, naming what was
 * running and what to do about it, because "connection refused" tells him
 * nothing about whether his laptop is asleep, off the Wi-Fi, or unpairing.
 */
object LaptopTools {
    const val SHELL = "laptop_shell"
    const val FILES = "laptop_files"
    const val BROWSER = "laptop_browser"

    fun definitions(): List<AgentToolDefinition> = listOf(shellDefinition(), filesDefinition(), browserDefinition())

    private fun shellDefinition() = AgentToolDefinition(
        name = SHELL,
        description = "Run a shell command on the user's laptop (Windows), not on the phone. " +
            "Use it when the phone cannot do the job: heavy work, real developer tools, git, a real Python with the office libraries, " +
            "or anything that needs the files already on his computer. The laptop must be on the same network with the Peacock Mythos bridge running. " +
            "Returns the exit code, stdout and stderr. On Windows the default shell is cmd.exe, so use Windows syntax (dir, type, not ls/cat) unless you know Git Bash is installed.",
        parameters = mapOf(
            "tool_title" to AgentToolParam("string", "A concise 5-10 word summary, shown to the user (e.g. 'Build the report on the laptop'). Same language as the user."),
            "command" to AgentToolParam("string", "The command to run on the laptop."),
            "cwd" to AgentToolParam("string", "Optional working directory on the laptop, absolute (e.g. C:\\\\Users\\\\Mostafa\\\\project)."),
            "timeout" to AgentToolParam("integer", "Timeout in seconds (default 120, max 900)."),
        ),
        required = listOf("tool_title", "command"),
        propertyOrdering = listOf("tool_title", "command", "cwd", "timeout"),
    )

    private fun browserDefinition() = AgentToolDefinition(
        name = BROWSER,
        description = "Drive a real Chromium running on the user's laptop — a desktop browser with a desktop user agent, not the phone's WebView. " +
            "Use it for any site that refuses a phone browser, needs a desktop layout, or needs to be seen rather than fetched. " +
            "action=navigate opens a URL; text returns the visible page text; click takes a CSS selector; type fills a field and optionally submits; " +
            "screenshot returns the page as an image you can look at; hand_over brings the page to the user's screen when the site needs a human " +
            "(login, a code, a captcha) and pass visible=false when they are done. " +
            "It cannot solve a captcha or log in for him, and sites that block automation can still block it.",
        parameters = mapOf(
            "tool_title" to AgentToolParam("string", "A concise 5-10 word summary, shown to the user. Same language as the user."),
            "action" to AgentToolParam("string", "navigate | text | click | type | screenshot | hand_over"),
            "url" to AgentToolParam("string", "For action=navigate: the http(s) URL to open."),
            "selector" to AgentToolParam("string", "For click/type: a CSS selector for the element."),
            "text" to AgentToolParam("string", "For action=type: what to type."),
            "submit" to AgentToolParam("boolean", "For action=type: submit the form after typing (default false)."),
            "note" to AgentToolParam("string", "For action=hand_over: one short line telling him what to do (e.g. 'سجّل الدخول بحسابك')."),
            "visible" to AgentToolParam("boolean", "For action=hand_over: true to show the page, false to hide it again."),
        ),
        required = listOf("tool_title", "action"),
        propertyOrdering = listOf("tool_title", "action", "url", "selector", "text", "submit", "note", "visible"),
    )

    private fun filesDefinition() = AgentToolDefinition(
        name = FILES,
        description = "Read, write and list files on the user's laptop (not the phone). " +
            "action=list returns the folder's entries; action=read returns a file's text (or base64 for binary, ask with encoding=base64); " +
            "action=write creates or overwrites a file with the content you give it. Use it to work on files that already exist on his computer, " +
            "or to put a finished file where he will find it.",
        parameters = mapOf(
            "tool_title" to AgentToolParam("string", "A concise 5-10 word summary, shown to the user. Same language as the user."),
            "action" to AgentToolParam("string", "list | read | write"),
            "path" to AgentToolParam("string", "Absolute path on the laptop (e.g. C:\\\\Users\\\\Mostafa\\\\Desktop\\\\report.docx)."),
            "content" to AgentToolParam("string", "For action=write: the text to write."),
            "encoding" to AgentToolParam("string", "For action=read: utf8 (default) or base64."),
            "max_bytes" to AgentToolParam("integer", "For action=read: cap in bytes (default 262144)."),
        ),
        required = listOf("tool_title", "action", "path"),
        propertyOrdering = listOf("tool_title", "action", "path", "content", "encoding", "max_bytes"),
    )

    suspend fun executeShell(argsJson: String, context: Context?): ToolExecutionResult {
        val args = runCatching { JSONObject(argsJson) }.getOrElse { JSONObject() }
        val toolTitle = args.optString("tool_title", SHELL)
        if (context == null) return fail("مفيش سياق للتطبيق.", toolTitle)
        val client = LaptopEngine.client(context)

        val command = args.optString("command").trim()
        if (command.isEmpty()) return fail("مفيش أمر يتنفذ.", toolTitle)
        val cwd = args.optString("cwd").takeIf { it.isNotBlank() }
        val timeout = args.optInt("timeout", 120).coerceIn(5, 900)
        gate("laptop", "اللاب — $command", "laptop")?.let { return fail(it, toolTitle) }

        val result = client?.shell(command, cwd, timeout * 1000)
            ?: LaptopEngine.tailscaleShell(
                if (cwd.isNullOrBlank()) command else "cd /d \"$cwd\" && $command",
                timeout * 1000,
            )
        return when (result) {
            is LaptopResult.Failed -> fail(
                "${result.message}\n\nاللي كان شغال على اللاب ووقف: $command",
                toolTitle,
            )
            is LaptopResult.Ok -> {
                val body = result.body
                val exit = body.optInt("exit_code", 0)
                val stdout = body.optString("stdout")
                val stderr = body.optString("stderr")
                val ms = body.optLong("ms")
                val truncated = body.optBoolean("truncated", false)
                val text = buildString {
                    append("Laptop: exit ").append(exit).append(" in ").append(ms).append(" ms\n")
                    if (stdout.isNotBlank()) append(stdout.trimEnd()).append('\n')
                    if (stderr.isNotBlank()) append("stderr:\n").append(stderr.trimEnd()).append('\n')
                    if (truncated) append("\n(output was cut off at the size limit)")
                }
                ToolExecutionResult(text, exit == 0, toolTitle = laptopTitle(toolTitle))
            }
        }
    }

    suspend fun executeFiles(argsJson: String, context: Context?): ToolExecutionResult {
        val args = runCatching { JSONObject(argsJson) }.getOrElse { JSONObject() }
        val toolTitle = args.optString("tool_title", FILES)
        if (context == null) return fail("مفيش سياق للتطبيق.", toolTitle)
        val client = LaptopEngine.client(context) ?: return fail(LaptopEngine.NOT_PAIRED, toolTitle)

        val path = args.optString("path").trim()
        if (path.isEmpty()) return fail("مفيش مسار.", toolTitle)
        val action = args.optString("action", "read").lowercase()

        if (action == "write") {
            gate("laptop", "اللاب — كتابة ملف: $path", path)?.let { return fail(it, toolTitle) }
        }
        val result = when (action) {
            "list" -> client.list(path)
            "write" -> client.write(path, text = args.optString("content"))
            "read" -> client.read(
                path,
                args.optInt("max_bytes", 262144).coerceIn(1, 16 * 1024 * 1024),
            )
            else -> return fail("action لازم تكون list أو read أو write.", toolTitle)
        }
        return when (result) {
            is LaptopResult.Failed -> fail("${result.message}\n\nاللي كان شغال على اللاب ووقف: $action $path", toolTitle)
            is LaptopResult.Ok -> ToolExecutionResult(render(action, result.body), true, toolTitle = laptopTitle(toolTitle))
        }
    }

    suspend fun executeBrowser(argsJson: String, sessionId: String?, context: Context?): ToolExecutionResult {
        val args = runCatching { JSONObject(argsJson) }.getOrElse { JSONObject() }
        val toolTitle = args.optString("tool_title", BROWSER)
        if (context == null) return fail("مفيش سياق للتطبيق.", toolTitle)
        val client = LaptopEngine.client(context)
        val action = args.optString("action").lowercase()
        if (action == "click" || action == "type") {
            val preview = "اللاب — متصفح $action: " + args.optString("selector") +
                if (action == "type") " ← " + args.optString("text").take(80) else ""
            gate(sessionId ?: "laptop", preview, "laptop-browser")?.let { return fail(it, toolTitle) }
        }

        val result = when (action) {
            "navigate" -> {
                val url = args.optString("url").trim()
                if (url.isEmpty()) return fail("مفيش لينك تفتحه.", toolTitle)
                client?.navigate(url) ?: LaptopEngine.tailscaleShell(
                    "C:\\Users\\smartech\\PeacockBridge\\peacock-browser.cmd text $url", 60_000,
                )
            }
            "text" -> client?.pageText() ?: LaptopEngine.tailscaleShell(
                "C:\\Users\\smartech\\PeacockBridge\\peacock-browser.cmd status", 60_000,
            )
            "click" -> {
                val selector = args.optString("selector").trim()
                if (selector.isEmpty()) return fail("محتاج selector للعنصر.", toolTitle)
                client?.click(selector) ?: LaptopEngine.tailscaleShell("C:\\Users\\smartech\\PeacockBridge\\peacock-browser.cmd click " + args.optString("url") + " \"" + selector + "\"", 60_000)
            }
            "type" -> {
                val selector = args.optString("selector").trim()
                if (selector.isEmpty()) return fail("محتاج selector للخانة.", toolTitle)
                client?.type(selector, args.optString("text"), args.optBoolean("submit", false)) ?: LaptopEngine.tailscaleShell("C:\\Users\\smartech\\PeacockBridge\\peacock-browser.cmd type " + args.optString("url") + " \"" + selector + "\" \"" + args.optString("text") + "\"", 60_000)
            }
            "screenshot" -> client?.screenshot() ?: LaptopEngine.tailscaleShell("C:\\Users\\smartech\\PeacockBridge\\peacock-browser.cmd screenshot " + args.optString("url") + " C:\\Users\\smartech\\.peacock-mythos\\workspace\\exports\\laptop.png", 90_000)
            "hand_over" -> client?.handOver(args.optBoolean("visible", true), args.optString("note").takeIf { it.isNotBlank() }) ?: LaptopEngine.tailscaleShell("C:\\Users\\smartech\\PeacockBridge\\peacock-browser.cmd login " + args.optString("url"), 60_000)
            else -> return fail("action لازم تكون navigate أو text أو click أو type أو screenshot أو hand_over.", toolTitle)
        }

        return when (result) {
            is LaptopResult.Failed -> fail("${result.message}\n\nاللي كان شغال على اللاب ووقف: متصفح — $action", toolTitle)
            is LaptopResult.Ok -> when (action) {
                "screenshot" -> saveScreenshot(result.body, sessionId, context, toolTitle)
                "text" -> {
                    val body = result.body
                    val text = body.optString("text").ifBlank { body.optString("stdout") }.take(20_000)
                    ToolExecutionResult(
                        "Laptop browser: ${body.optString("title")} — ${body.optString("url")}\n\n$text",
                        true,
                        toolTitle = laptopTitle(toolTitle),
                    )
                }
                "hand_over" -> ToolExecutionResult(
                    if (result.body.optBoolean("visible")) "الصفحة ظهرت على شاشة اللاب. قوله يعمل اللي محتاج وبعدين كمّل."
                    else "قفلت نافذة المتصفح على اللاب.",
                    true,
                    toolTitle = laptopTitle(toolTitle),
                )
                else -> ToolExecutionResult(
                    "Laptop browser: ${result.body.optString("title")} — ${result.body.optString("url")}",
                    true,
                    toolTitle = laptopTitle(toolTitle),
                )
            }
        }
    }

    /**
     * A page screenshot lands in the session's attachments, the same place the
     * phone's own screenshots go, so the agent can look at it with read_image.
     */
    private fun saveScreenshot(
        body: JSONObject,
        sessionId: String?,
        context: Context,
        toolTitle: String,
    ): ToolExecutionResult {
        if (sessionId.isNullOrBlank()) return fail("مفيش جلسة أحفظ فيها الصورة.", toolTitle)
        return try {
            val bytes = android.util.Base64.decode(body.optString("base64"), android.util.Base64.DEFAULT)
            val dir = java.io.File(context.filesDir, "minis-sessions/$sessionId/attachments").apply { mkdirs() }
            val name = "laptop-${System.currentTimeMillis()}.png"
            java.io.File(dir, name).writeBytes(bytes)
            ToolExecutionResult(
                "Screenshot of ${body.optString("width")}x${body.optString("height")} saved to /var/minis/attachments/$name. Call read_image on it to look at the page.",
                true,
                toolTitle = laptopTitle(toolTitle),
                imageLinuxPath = "/var/minis/attachments/$name",
            )
        } catch (error: Exception) {
            fail("مش قادر أحفظ صورة الصفحة: ${error.message}", toolTitle)
        }
    }

    private fun render(action: String, body: JSONObject): String = when (action) {
        "list" -> {
            val entries = body.optJSONArray("entries")
            buildString {
                append(body.optString("path")).append(":\n")
                for (index in 0 until (entries?.length() ?: 0)) {
                    val entry = entries?.optJSONObject(index) ?: continue
                    val type = entry.optString("type")
                    val size = entry.optLong("size")
                    append(if (type == "dir") "[dir]  " else "       ").append(entry.optString("name"))
                    if (type != "dir") append("  (").append(size).append(" bytes)")
                    append('\n')
                }
            }
        }
        "write" -> "wrote ${body.optLong("size")} bytes to ${body.optString("path")}"
        else -> {
            val text = body.optString("text")
            val base64 = body.optString("base64")
            buildString {
                append(body.optString("path")).append(" (").append(body.optLong("size")).append(" bytes")
                if (body.optBoolean("truncated")) append(", truncated")
                append(")\n")
                append(if (text.isNotEmpty()) text else "base64: $base64")
            }
        }
    }

    /**
     * Full laptop control from the phone, behind the same approval card as
     * every other sensitive step: shell, file writes and browser click/type
     * ask first (BALANCED), reads and navigation stay free.
     */
    private suspend fun gate(sessionId: String, preview: String, target: String): String? =
        when (val outcome = RiskGate.check(
            sessionId.ifBlank { "laptop" },
            GuardKind.SHELL,
            RiskAssessment(RiskClass.REMOTE, "تنفيذ على اللاب بتاعك", target),
            preview = preview,
            canonicalAction = preview,
        )) {
            is GateOutcome.Allowed -> null
            is GateOutcome.Denied -> outcome.message
        }

    private fun fail(message: String, toolTitle: String) =
        ToolExecutionResult("Error: $message", false, toolTitle = laptopTitle(toolTitle))

    /** The chat card must say the work happened on the laptop, not on the phone. */
    private fun laptopTitle(toolTitle: String): String =
        if (toolTitle.startsWith("اللاب")) toolTitle else "اللاب — $toolTitle"
}
