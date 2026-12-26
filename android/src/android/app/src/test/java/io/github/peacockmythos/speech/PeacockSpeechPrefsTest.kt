package io.github.peacockmythos.speech

import com.openminis.app.ui.chat.AssistantBlock
import com.openminis.app.ui.chat.ToolBlockStatus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PeacockSpeechPrefsTest {
    @Test
    fun `extractFinalReplyText keeps only text after the last tool block`() {
        val blocks = listOf(
            AssistantBlock(id = "1", kind = "text", content = "Let me check that file first."),
            AssistantBlock(id = "2", kind = "tool_use", toolStatus = ToolBlockStatus.SUCCESS),
            AssistantBlock(id = "3", kind = "text", content = "Now running a quick check."),
            AssistantBlock(id = "4", kind = "tool_use", toolStatus = ToolBlockStatus.SUCCESS),
            AssistantBlock(id = "5", kind = "thinking", content = "internal reasoning"),
            AssistantBlock(id = "6", kind = "text", content = "Here is the final answer."),
        )
        assertEquals(
            "Here is the final answer.",
            PeacockSpeechPrefs.extractFinalReplyText(blocks, "fallback"),
        )
    }

    @Test
    fun `extractFinalReplyText returns all text when no tools ran`() {
        val blocks = listOf(
            AssistantBlock(id = "1", kind = "text", content = "First paragraph."),
            AssistantBlock(id = "2", kind = "text", content = "Second paragraph."),
        )
        assertEquals(
            "First paragraph.\n\nSecond paragraph.",
            PeacockSpeechPrefs.extractFinalReplyText(blocks, "fallback"),
        )
    }

    @Test
    fun `extractFinalReplyText falls back to content when blocks are empty`() {
        assertEquals(
            "Plain reply",
            PeacockSpeechPrefs.extractFinalReplyText(emptyList(), "  Plain reply  "),
        )
    }

    @Test
    fun `extractFinalReplyText does not replay pre-tool narration when no text follows`() {
        val blocks = listOf(
            AssistantBlock(id = "1", kind = "text", content = "Running command..."),
            AssistantBlock(id = "2", kind = "tool_use", toolStatus = ToolBlockStatus.SUCCESS),
        )
        assertEquals(
            "",
            PeacockSpeechPrefs.extractFinalReplyText(blocks, "Running command..."),
        )
    }

    @Test
    fun `built-in voice input button defaults off but remains escapable while active`() {
        assertFalse(PeacockSpeechPrefs.DEFAULT_SHOW_VOICE_INPUT)
        assertFalse(PeacockSpeechPrefs.shouldShowComposerMic(showVoiceInputButton = false, isVoiceActive = false))
        assertTrue(PeacockSpeechPrefs.shouldShowComposerMic(showVoiceInputButton = false, isVoiceActive = true))
        assertTrue(PeacockSpeechPrefs.shouldShowComposerMic(showVoiceInputButton = true, isVoiceActive = false))
    }
}
