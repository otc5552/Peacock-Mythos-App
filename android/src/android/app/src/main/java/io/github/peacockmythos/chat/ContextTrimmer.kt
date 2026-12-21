package io.github.peacockmythos.chat

import com.openminis.app.data.model.AgentContentPart
import com.openminis.app.data.model.LLMMessage

/**
 * Shortening a conversation without asking the model to do it.
 *
 * The model-based summary is an improvement, not the mechanism: it needs a model call, and the
 * moment the model is what is failing - a local server refusing an oversized request, a timeout,
 * an unparsable answer - a summary that depends on it cannot run. So the deterministic pass runs
 * first and always: it drops old tool results, then the oldest whole rounds, and it never touches
 * the system prompt or the last few turns.
 *
 * Pairing is preserved on purpose: a tool result is replaced by a short stub rather than deleted,
 * so an assistant's tool call never goes out without its result. That shape is what every
 * OpenAI-compatible provider answers with a 400 about a missing call_id.
 */
object ContextTrimmer {

    /** How many trailing messages are never touched: the turn in flight and the one before it. */
    const val KEEP_RECENT = 6

    data class Outcome(val messages: List<LLMMessage>, val changed: Boolean, val what: String)

    private fun isToolResult(m: LLMMessage): Boolean =
        m.contentParts.any { it is AgentContentPart.ToolResult }

    private fun isRoundStart(m: LLMMessage): Boolean =
        m.role == LLMMessage.Role.USER && !isToolResult(m)

    /**
     * One reduction step: the smallest thing that makes the history shorter without breaking a
     * round. Returns null when there is nothing left to drop safely.
     */
    fun reduceOnce(messages: List<LLMMessage>, keepRecent: Int = KEEP_RECENT): Outcome? {
        if (messages.size <= keepRecent) return null
        val protectFrom = messages.size - keepRecent

        // 1. an old tool result becomes a stub: cheap, and it keeps the call/result pairing
        for (i in 0 until protectFrom) {
            val m = messages[i]
            if (!isToolResult(m)) continue
            val size = m.content.length + m.contentParts.sumOf { part ->
                (part as? AgentContentPart.ToolResult)?.content?.length ?: 0
            }
            val stubbed = m.copy(
                content = "[older tool result dropped to fit the model's window: $size chars]",
                contentParts = m.contentParts.filterNot { it is AgentContentPart.ToolResult },
            )
            val next = messages.toMutableList().also { it[i] = stubbed }
            return Outcome(next, true, "older tool result")
        }

        // 2. otherwise drop the oldest whole round, leaving the tail alone
        val firstStart = messages.indexOfFirst { isRoundStart(it) }
        if (firstStart < 0 || firstStart >= protectFrom) return null
        var nextStart = -1
        for (i in firstStart + 1 until messages.size) {
            if (isRoundStart(messages[i])) { nextStart = i; break }
        }
        if (nextStart < 0 || nextStart >= protectFrom) return null
        val next = messages.subList(0, firstStart) + messages.subList(nextStart, messages.size)
        return Outcome(next, true, "oldest round")
    }

    /**
     * What one trim pass is allowed to do, with the caller deciding whether the result fits.
     *
     * [fits] must measure the candidate it is given - never a cached view of the old history.
     * Measuring the stale view is how a trim turns into a loop that empties the conversation
     * while reporting that nothing worked.
     */
    data class Result(
        val messages: List<LLMMessage>,
        val steps: Int,
        val fits: Boolean,
        val verdict: String,
        /** Whole messages no longer sent in this request. */
        val leftOut: Int = 0,
        /** Old tool results replaced by a short note - still sent, so nothing is unpaired. */
        val stubbed: Int = 0,
    )

    fun reduceUntil(
        messages: List<LLMMessage>,
        maxSteps: Int = 24,
        keepRecent: Int = KEEP_RECENT,
        fits: (List<LLMMessage>) -> Boolean,
    ): Result {
        var current = messages
        if (fits(current)) return Result(current, 0, true, "")
        var steps = 0
        var leftOut = 0
        var stubbed = 0
        while (steps < maxSteps) {
            val next = reduceOnce(current, keepRecent) ?: break
            val removed = current.size - next.messages.size
            leftOut += removed
            if (removed == 0) stubbed += 1
            current = next.messages
            steps += 1
            if (fits(current)) return Result(current, steps, true, "", leftOut, stubbed)
        }
        return Result(current, steps, false, describeLargest(current), leftOut, stubbed)
    }

    /** Which single thing is too large, when even an empty history would not fit. */
    fun describeLargest(messages: List<LLMMessage>): String {
        val system = messages.firstOrNull { it.role == LLMMessage.Role.USER && it.content.startsWith("You are") }
        val biggest = messages.maxByOrNull { it.content.length }
        val biggestChars = biggest?.content?.length ?: 0
        return when {
            system != null && system.content.length >= biggestChars ->
                "the system prompt is the largest part (${system.content.length} chars)"
            biggest == null -> "the history is empty"
            isToolResult(biggest) -> "one tool result is too large on its own (${biggestChars} chars)"
            biggest.role == LLMMessage.Role.USER -> "your message is too large on its own (${biggestChars} chars)"
            else -> "one assistant message is too large on its own (${biggestChars} chars)"
        }
    }
}
