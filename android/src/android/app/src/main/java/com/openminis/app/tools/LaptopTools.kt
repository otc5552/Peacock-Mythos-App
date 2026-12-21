package com.openminis.app.tools

import android.content.Context
import com.openminis.app.data.model.AgentToolDefinition
import com.openminis.app.data.model.AgentToolParam
import com.openminis.app.laptop.LaptopEngine
import com.openminis.app.laptop.LaptopResult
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

    fun definitions(): List<AgentToolDefinition> = listOf(shellDefinition(), filesDefinition())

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
        val client = LaptopEngine.client(context) ?: return fail(LaptopEngine.NOT_PAIRED, toolTitle)

        val command = args.optString("command").trim()
        if (command.isEmpty()) return fail("مفيش أمر يتنفذ.", toolTitle)
        val cwd = args.optString("cwd").takeIf { it.isNotBlank() }
        val timeout = args.optInt("timeout", 120).coerceIn(5, 900)

        return when (val result = client.shell(command, cwd, timeout * 1000)) {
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

    private fun fail(message: String, toolTitle: String) =
        ToolExecutionResult("Error: $message", false, toolTitle = laptopTitle(toolTitle))

    /** The chat card must say the work happened on the laptop, not on the phone. */
    private fun laptopTitle(toolTitle: String): String =
        if (toolTitle.startsWith("اللاب")) toolTitle else "اللاب — $toolTitle"
}
