package io.github.peacockmythos.chat

import com.openminis.app.data.model.AgentContentPart
import com.openminis.app.data.model.LLMMessage
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The dead-end this file exists for: a chat whose history is over the model's window, on a model
 * that cannot be asked to summarize it. The trim has to make progress on its own, keep the tool
 * call/result pairs intact, and never touch the last turns.
 */
class ContextTrimmerTest {

    private fun user(text: String) = LLMMessage(role = LLMMessage.Role.USER, content = text)
    private fun assistant(text: String) = LLMMessage(role = LLMMessage.Role.ASSISTANT, content = text)
    private fun toolResult(text: String) = LLMMessage(
        role = LLMMessage.Role.USER,
        content = text,
        contentParts = listOf(AgentContentPart.ToolResult(id = "c1", name = "shell", content = text)),
    )

    @Test
    fun `an old tool result is stubbed before any turn is dropped`() {
        val history = listOf(
            user("first question"),
            assistant("calling a tool"),
            toolResult("a very long tool output ".repeat(50)),
            user("second question"),
            assistant("answer"),
            user("third"),
            assistant("answer"),
            user("fourth"),
            assistant("answer"),
        )
        val outcome = ContextTrimmer.reduceOnce(history)
        assertNotNull(outcome)
        assertEquals("older tool result", outcome!!.what)
        // same number of messages: the pairing survives, only the payload is gone
        assertEquals(history.size, outcome.messages.size)
        val stubbed = outcome.messages[2]
        assertTrue(stubbed.content.contains("dropped"))
        assertTrue(stubbed.contentParts.none { it is AgentContentPart.ToolResult })
    }

    @Test
    fun `when no tool results are left the oldest whole round goes`() {
        // Six rounds, not four: KEEP_RECENT protects the last six messages, so a four-round
        // history has nothing droppable at all and this test would be asserting a trim that the
        // mechanism is designed to refuse.
        val history = listOf(
            user("q1"), assistant("a1"),
            user("q2"), assistant("a2"),
            user("q3"), assistant("a3"),
            user("q4"), assistant("a4"),
            user("q5"), assistant("a5"),
            user("q6"), assistant("a6"),
        )
        val outcome = ContextTrimmer.reduceOnce(history)
        assertNotNull(outcome)
        assertEquals("oldest round", outcome!!.what)
        assertEquals(history.size - 2, outcome.messages.size)
        assertEquals("q2", outcome.messages.first().content)
    }

    @Test
    fun `the last turns are never touched`() {
        val tail = listOf(user("q4"), assistant("a4"), user("q5"), assistant("a5"))
        val history = listOf(user("q1"), assistant("a1"), user("q2"), assistant("a2")) + tail
        var current = history
        repeat(10) {
            val outcome = ContextTrimmer.reduceOnce(current) ?: return@repeat
            current = outcome.messages
        }
        // whatever is left must end with the same tail, in the same order
        assertTrue(current.takeLast(4).map { it.content } == tail.map { it.content })
    }

    @Test
    fun `nothing left to drop returns null instead of an empty history`() {
        val history = listOf(user("q"), assistant("a"))
        assertNull(ContextTrimmer.reduceOnce(history))
    }

    @Test
    fun `trimming stops as soon as the candidate fits`() {
        // The regression this pins: measuring a cached view instead of the candidate made the
        // loop keep trimming after it had already fit, down to the last few messages.
        val history = (1..6).flatMap { listOf(user("q$it"), assistant("a$it")) }
        val result = ContextTrimmer.reduceUntil(history) { candidate -> candidate.size <= 8 }
        assertTrue(result.fits)
        assertEquals(8, result.messages.size)
        assertEquals(2, result.steps)
        assertEquals("", result.verdict)
        // what the chat line reports: four whole messages left out, nothing stubbed
        assertEquals(4, result.leftOut)
        assertEquals(0, result.stubbed)
    }

    @Test
    fun `stubbing a tool result counts as a stub, not as a message left out`() {
        val history = listOf(
            user("q1"),
            toolResult("y".repeat(400)),
            assistant("a1"),
            user("q2"), assistant("a2"),
            user("q3"), assistant("a3"),
            user("q4"), assistant("a4"),
        )
        // only one step fits before the tail is protected: the stub
        val result = ContextTrimmer.reduceUntil(history) { candidate ->
            candidate.none { it.contentParts.any { p -> p is AgentContentPart.ToolResult } }
        }
        assertTrue(result.fits)
        assertEquals(1, result.stubbed)
        assertEquals(0, result.leftOut)
    }

    @Test
    fun `when nothing can fit it stops at the protected tail and names the culprit`() {
        val history = (1..6).flatMap { listOf(user("q$it"), assistant("a$it")) }
        val result = ContextTrimmer.reduceUntil(history) { false }
        assertTrue(!result.fits)
        assertTrue(result.messages.size >= ContextTrimmer.KEEP_RECENT)
        assertTrue(result.verdict.isNotBlank())
    }

    @Test
    fun `the caller's list is never mutated - the trim is a prompt-side view`() {
        // The saved thread lives behind chatRepository.appendMessage and is rebuilt from the DB on
        // load; this object only ever produces a new list. If it mutated the caller's list, a trim
        // would silently rewrite the history the UI and the next load read.
        val history = mutableListOf(
            user("q1"),
            toolResult("z".repeat(200)),
            assistant("a1"),
            user("q2"), assistant("a2"),
            user("q3"), assistant("a3"),
            user("q4"), assistant("a4"),
        )
        val before = history.toList()
        val outcome = ContextTrimmer.reduceOnce(history)
        assertNotNull(outcome)
        assertEquals(before, history)
        assertEquals(9, history.size)
        assertTrue(outcome!!.messages !== history)
    }

    @Test
    fun `the verdict names the oversized part`() {
        val big = user("x".repeat(4000))
        val verdict = ContextTrimmer.describeLargest(listOf(user("hi"), big))
        assertTrue(verdict.contains("message is too large"))
        val toolVerdict = ContextTrimmer.describeLargest(listOf(toolResult("y".repeat(4000))))
        assertTrue(toolVerdict.contains("tool result"))
    }
}
