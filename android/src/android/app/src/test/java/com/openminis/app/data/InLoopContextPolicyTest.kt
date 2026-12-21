package com.openminis.app.data

import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * [T-android-auto-compact-inloop] Pins the ContextPolicy behaviour the in-loop
 * guard in ChatViewModel.runAgentLoop depends on (iOS f70ac173).
 *
 * Peacock Mythos: under 32K is the local model. It neither compacts nor reports
 * exhaustion: history is trimmed deterministically in the app and capped by the
 * bridge guard, so the chat proceeds instead of looping on context-limit notices.
 */
class InLoopContextPolicyTest {

    @Test
    fun `large windows can auto-compact`() {
        val window = 200_000
        val p = ContextPolicy.forContextWindow(window)
        assertEquals(
            ContextPolicy.CheckResult.NEEDS_COMPACT,
            p.check(p.compactThreshold, window),
        )
    }

    @Test
    fun `mid windows can auto-compact`() {
        val window = 100_000
        val p = ContextPolicy.forContextWindow(window)
        assertEquals(
            ContextPolicy.CheckResult.NEEDS_COMPACT,
            p.check(p.compactThreshold + 1, window),
        )
    }

    @Test
    fun `small windows never ask for compaction - only exhaustion`() {
        // 32K-64K tier: offload only, compactThreshold = 0.
        val window = 40_000
        val p = ContextPolicy.forContextWindow(window)
        assertEquals(0, p.compactThreshold)
        assertEquals(
            ContextPolicy.CheckResult.EXHAUSTED,
            p.check(window - 1_000, window),
        )
    }

    @Test
    fun `tiny local windows bypass compaction and exhaustion`() {
        val window = 16_384
        val p = ContextPolicy.forContextWindow(window)
        assertEquals(0, p.compactThreshold)
        assertEquals(
            ContextPolicy.CheckResult.OK,
            p.check(window - 100, window),
        )
        assertEquals(
            ContextPolicy.CheckResult.OK,
            p.check(window * 4, window),
        )
    }

    @Test
    fun `an idle context proceeds untouched`() {
        val window = 200_000
        val p = ContextPolicy.forContextWindow(window)
        assertEquals(ContextPolicy.CheckResult.OK, p.check(1_000, window))
    }

    @Test
    fun `compaction is only requested at or above the threshold`() {
        val window = 200_000
        val p = ContextPolicy.forContextWindow(window)
        assertEquals(
            ContextPolicy.CheckResult.OK,
            p.check(p.compactThreshold - 1, window),
        )
    }
}
