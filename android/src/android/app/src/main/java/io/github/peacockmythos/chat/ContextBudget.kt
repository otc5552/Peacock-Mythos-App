package io.github.peacockmythos.chat

/** Request budgets derived from the active model, including its configured context cap. */
object ContextBudget {
    private const val DEFAULT_OUTPUT_TOKENS = 4_096

    /**
     * What to assume when the provider publishes no context window for the model.
     *
     * The model-id heuristics guess 128K so the context slider does not collapse. That guess is
     * fine for a slider and wrong for a request: when it is too big the request goes out over the
     * real limit and the provider refuses the whole turn ("Message too long: 16826 tokens exceeds
     * the 16384-token context window"). Being early to compact costs a summary; being late costs
     * the conversation. So an unpublished window is treated as this floor, not as 128K.
     */
    const val UNKNOWN_WINDOW = 16_384

    data class Plan(
        val window: Int,
        val fixedTokens: Int,
        val outputReserve: Int,
        val hardLimit: Int,
        val compactThreshold: Int,
        val offloadThreshold: Int,
        val targetTokens: Int,
        val offloadTarget: Int,
    ) {
        /** Budget for replayed turns after charging the system prompt, schemas and summary. */
        fun replayBudget(summaryTokens: Int = 0): Int =
            (targetTokens.toLong() - fixedTokens - summaryTokens.coerceAtLeast(0))
                .coerceAtLeast(0).toInt()
    }

    /**
     * Reserve the requested output, up to 15% of the window (at least 4096 when available).
     * Fixed instructions and schemas are counted before applying history watermarks. This
     * avoids a large fixed prompt causing repeated attempts to reach an impossible target.
     * This reserve sets maintenance watermarks, not the maximum generated reply. The caller
     * separately limits actual requested output to the space left by the outgoing input.
     */
    fun forModel(contextWindow: Int, maxOutputTokens: Int, fixedTokens: Int = 0): Plan {
        val window = contextWindow.coerceAtLeast(0)
        val fixed = fixedTokens.coerceAtLeast(0)
        val requested = maxOutputTokens.takeIf { it > 0 } ?: DEFAULT_OUTPUT_TOKENS
        val reserveCap = maxOf(DEFAULT_OUTPUT_TOKENS, share(window, 15))
        val reserve = minOf(requested, reserveCap, window)
        val hard = window - reserve
        val usable = (hard.toLong() - fixed).coerceAtLeast(0).toInt()
        fun watermark(percent: Int): Int =
            (fixed.toLong() + share(usable, percent)).coerceAtMost(hard.toLong()).toInt()
        val target = watermark(50)
        return Plan(
            window = window,
            fixedTokens = fixed,
            outputReserve = reserve,
            hardLimit = hard,
            compactThreshold = watermark(90),
            offloadThreshold = watermark(75),
            targetTokens = target,
            offloadTarget = target,
        )
    }

    private fun share(tokens: Int, percent: Int): Int = (tokens.toLong() * percent / 100).toInt()
}
