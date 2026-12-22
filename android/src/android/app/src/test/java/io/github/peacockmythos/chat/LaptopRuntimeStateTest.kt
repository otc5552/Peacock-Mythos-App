package io.github.peacockmythos.chat

import com.openminis.app.laptop.LaptopResult
import com.openminis.app.laptop.LaptopRuntimeState
import org.json.JSONObject
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The line under the composer has three states, and the difference between them is the whole
 * point: whether a turn sent now can touch the user's accounts, and what to do when it cannot.
 */
class LaptopRuntimeStateTest {

    @Test
    fun `paired and answering says the account tools are available`() {
        val state = LaptopRuntimeState.from("Mostafa-Laptop", LaptopResult.Ok(JSONObject()))
        assertTrue(state is LaptopRuntimeState.Paired)
        assertTrue(state.canReachAccounts)
        val line = state.line()
        assertTrue(line.contains("Mostafa-Laptop"))
        assertTrue(line.contains("متاحة"))
    }

    @Test
    fun `paired but the runtime is down says they are not, and what to do`() {
        val state = LaptopRuntimeState.from(
            "Mostafa-Laptop",
            LaptopResult.Failed("اللاب مبطّأ أو مش بيرد."),
        )
        assertTrue(state is LaptopRuntimeState.Down)
        assertFalse(state.canReachAccounts)
        val line = state.line()
        assertTrue(line.contains("Mostafa-Laptop"))
        assertTrue(line.contains("مش شغال"))
        assertTrue(line.contains("تشغيل الجسر"))
    }

    @Test
    fun `not paired says the chat runs in the app and the account tools are not here`() {
        val state = LaptopRuntimeState.from(null, null)
        assertTrue(state is LaptopRuntimeState.NotPaired)
        assertFalse(state.canReachAccounts)
        val line = state.line()
        assertTrue(line.contains("جوه التطبيق"))
        assertTrue(line.contains("مش متاحة"))
        assertTrue(line.contains("حساباتك"))
    }

    @Test
    fun `tailscale bridge without QR pairing still reaches accounts`() {
        val state = LaptopRuntimeState.from(null, null, tailscaleBridge = true)
        assertTrue(state is LaptopRuntimeState.TailscaleBridge)
        assertTrue(state.canReachAccounts)
        assertTrue(state.line().contains("متاحة"))
    }

    @Test
    fun `a pairing with no answer is never reported as not paired`() {
        // Silent fall back to the in-app runtime is the bug this pins: a paired laptop that does
        // not answer must not look like "no laptop", because the fix and the tools differ.
        assertTrue(LaptopRuntimeState.from("Laptop", null) is LaptopRuntimeState.Down)
    }
}
