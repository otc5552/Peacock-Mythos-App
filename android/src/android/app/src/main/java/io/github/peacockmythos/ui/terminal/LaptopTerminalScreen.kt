package io.github.peacockmythos.ui.terminal

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.openminis.app.laptop.LaptopBridgeStore
import com.openminis.app.laptop.LaptopClient
import com.openminis.app.laptop.LaptopEngine
import com.openminis.app.laptop.LaptopResult
import io.github.peacockmythos.guard.GateOutcome
import io.github.peacockmythos.guard.GuardKind
import io.github.peacockmythos.guard.RiskAssessment
import io.github.peacockmythos.guard.RiskClass
import io.github.peacockmythos.guard.RiskGate
import kotlinx.coroutines.launch

/**
 * The terminal, on the laptop.
 *
 * The phone has no Linux runtime in this build and never runs a command itself: every line typed
 * here goes over the bridge to the paired laptop, and the screen says so above the output so there
 * is never a question of which machine just ran something.
 *
 * Nothing is bypassed. Each command goes through [RiskGate] exactly as the agent's own shell tool
 * does, so a sensitive one raises the same card in the same queue, and a denial is a denial here
 * too.
 */
private sealed interface Line {
    data class Typed(val text: String) : Line
    data class Out(val text: String) : Line
    data class Err(val text: String) : Line
    data class Note(val text: String) : Line
}

@Composable
fun LaptopTerminalScreen(
    onBack: () -> Unit,
    onOpenPairing: () -> Unit,
    initCommand: String? = null,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val store = remember { LaptopBridgeStore(context) }
    var paired by remember { mutableStateOf(store.current()) }
    var lines by remember { mutableStateOf(listOf<Line>()) }
    var input by remember { mutableStateOf(initCommand.orEmpty()) }
    var running by remember { mutableStateOf(false) }
    var history by remember { mutableStateOf(listOf<String>()) }
    var historyIndex by remember { mutableStateOf(-1) }
    val listState = rememberLazyListState()

    LaunchedEffect(Unit) {
        paired = store.current()
        if (paired == null) {
            lines = lines + Line.Note(LaptopEngine.NOT_PAIRED)
        } else {
            lines = lines + Line.Note("متصل بـ ${paired?.displayName}. كل أمر هنا بيتنفذ على اللاب.")
        }
    }
    LaunchedEffect(lines.size) {
        if (lines.isNotEmpty()) listState.animateScrollToItem(lines.size - 1)
    }

    fun submit() {
        val command = input.trim()
        if (command.isEmpty() || running) return
        val current = store.current()
        if (current == null) {
            paired = null
            lines = lines + Line.Note(LaptopEngine.NOT_PAIRED)
            return
        }
        input = ""
        history = history + command
        historyIndex = -1
        lines = lines + Line.Typed(command)
        running = true
        scope.launch {
            // Peacock Mythos: a command that only looks at things runs; anything that writes,
            // deletes, installs or reaches the network keeps its card.
            val gate: GateOutcome =
                if (io.github.peacockmythos.guard.ReadOnlyShell.enabled(context) &&
                    io.github.peacockmythos.guard.ReadOnlyShell.isReadOnly(command)
                ) {
                    GateOutcome.Allowed()
                } else {
                    RiskGate.check(
                        "terminal",
                        GuardKind.SHELL,
                        RiskAssessment(RiskClass.REMOTE, "تنفيذ على اللاب بتاعك", "laptop"),
                        preview = "اللاب — $command",
                        canonicalAction = command,
                    )
                }
            when (gate) {
                is GateOutcome.Denied -> {
                    lines = lines + Line.Err("اتلغى: ${gate.message}")
                }
                is GateOutcome.Allowed -> {
                    when (val result = LaptopClient(current).shell(command, null, 120_000)) {
                        is LaptopResult.Failed -> lines = lines + Line.Err(result.message)
                        is LaptopResult.Ok -> {
                            val body = result.body
                            val stdout = body.optString("stdout").trimEnd()
                            val stderr = body.optString("stderr").trimEnd()
                            if (stdout.isNotBlank()) lines = lines + Line.Out(stdout)
                            if (stderr.isNotBlank()) lines = lines + Line.Err(stderr)
                            val exit = body.optInt("exit_code", 0)
                            val ms = body.optLong("ms")
                            lines = lines + Line.Note("exit $exit · ${ms}ms · على ${current.displayName}")
                        }
                    }
                }
            }
            running = false
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background)
            .statusBarsPadding()
            .navigationBarsPadding()
            .imePadding(),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            TextButton(onClick = onBack) { Text("رجوع") }
            Spacer(Modifier.width(4.dp))
            Column(Modifier.weight(1f)) {
                Text("التيرمنال", style = MaterialTheme.typography.titleMedium)
                Text(
                    "بيشتغل على اللاب — مش على التليفون",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            TextButton(onClick = { lines = emptyList() }) { Text("مسح") }
        }

        Surface(
            color = MaterialTheme.colorScheme.surfaceVariant,
            shape = RoundedCornerShape(10.dp),
            modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 4.dp),
        ) {
            Column(Modifier.padding(10.dp)) {
                val name = paired?.displayName
                if (name == null) {
                    Text("مفيش لاب متوصل. كل أمر هنا محتاج اللاب يكون مفتوح.", style = MaterialTheme.typography.bodySmall)
                    Text(
                        LaptopEngine.NOT_PAIRED,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    Spacer(Modifier.width(8.dp))
                    Button(onClick = { paired = store.current(); if (paired == null) onOpenPairing() }) {
                        Text("اربط اللاب")
                    }
                } else {
                    Text(
                        "كل أمر بتكتبه هنا بيتنفذ على $name. التليفون بيكتب ويعرض بس.",
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
            }
        }

        Box(Modifier.weight(1f).fillMaxWidth()) {
            LazyColumn(
                state = listState,
                modifier = Modifier.fillMaxSize().padding(horizontal = 12.dp),
            ) {
                items(lines) { line ->
                    val style = TextStyle(
                        fontFamily = FontFamily.Monospace,
                        fontSize = 13.sp,
                        lineHeight = 18.sp,
                        color = when (line) {
                            is Line.Typed -> MaterialTheme.colorScheme.primary
                            is Line.Err -> MaterialTheme.colorScheme.error
                            is Line.Note -> MaterialTheme.colorScheme.onSurfaceVariant
                            is Line.Out -> MaterialTheme.colorScheme.onBackground
                        },
                    )
                    androidx.compose.runtime.CompositionLocalProvider(
                        LocalLayoutDirection provides LayoutDirection.Ltr,
                    ) {
                        Text(
                            text = when (line) {
                                is Line.Typed -> "$ ${line.text}"
                                is Line.Out -> line.text
                                is Line.Err -> line.text
                                is Line.Note -> line.text
                            },
                            style = style,
                            modifier = Modifier.fillMaxWidth().padding(vertical = 2.dp),
                        )
                    }
                }
            }
        }

        Row(
            modifier = Modifier.fillMaxWidth().padding(8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            TextButton(
                onClick = {
                    if (history.isEmpty()) return@TextButton
                    val next = if (historyIndex < 0) history.size - 1 else (historyIndex - 1).coerceAtLeast(0)
                    historyIndex = next
                    input = history[next]
                },
            ) { Text("↑") }
            TextButton(
                onClick = {
                    if (history.isEmpty() || historyIndex < 0) return@TextButton
                    val next = historyIndex + 1
                    if (next >= history.size) {
                        historyIndex = -1
                        input = ""
                    } else {
                        historyIndex = next
                        input = history[next]
                    }
                },
            ) { Text("↓") }
            androidx.compose.runtime.CompositionLocalProvider(
                LocalLayoutDirection provides LayoutDirection.Ltr,
            ) {
                OutlinedTextField(
                    value = input,
                    onValueChange = { input = it },
                    modifier = Modifier.weight(1f),
                    textStyle = TextStyle(fontFamily = FontFamily.Monospace, fontSize = 14.sp),
                    placeholder = { Text("اكتب أمر…", fontSize = 13.sp) },
                    maxLines = 4,
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                    keyboardActions = KeyboardActions(onSend = { submit() }),
                )
            }
            Button(onClick = { submit() }, enabled = !running) {
                Text(if (running) "…" else "شغّل")
            }
        }
    }
}
