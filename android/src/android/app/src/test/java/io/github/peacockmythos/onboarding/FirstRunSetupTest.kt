package io.github.peacockmythos.onboarding

import io.github.peacockmythos.ui.onboarding.FirstRunSetup
import io.github.peacockmythos.ui.onboarding.FirstRunSetup.Stage
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FirstRunSetupTest {

    @Test
    fun `a fresh install is walked through the setup until Start`() {
        assertTrue(FirstRunSetup.needed(hasSessions = false, done = false))
        // Start tapped: the setup is over, and it stays over with no conversation yet.
        assertFalse(FirstRunSetup.needed(hasSessions = false, done = true))
    }

    @Test
    fun `an existing install with conversations never sees the setup`() {
        assertFalse(FirstRunSetup.needed(hasSessions = true, done = false))
        assertFalse(FirstRunSetup.needed(hasSessions = true, done = true))
    }

    @Test
    fun `no account and no provider is needed to reach the chat`() {
        // The phone answers nothing by itself and the laptop needs no sign-in, so a phone that
        // never signs in is a normal phone: the setup does not come back on it.
        assertEquals(Stage.MEET, FirstRunSetup.stage(signedIn = false, handsSeen = true, handsPossible = true, welcomeSeen = true))
    }

    @Test
    fun `the pages come in order - welcome, hands, meet`() {
        assertEquals(Stage.WELCOME, FirstRunSetup.stage(signedIn = false, handsSeen = false, handsPossible = true))
        assertEquals(Stage.HANDS, FirstRunSetup.stage(signedIn = false, handsSeen = false, handsPossible = true, welcomeSeen = true))
        assertEquals(Stage.MEET, FirstRunSetup.stage(signedIn = false, handsSeen = true, handsPossible = true, welcomeSeen = true))
        // A phone too old for Hands skips that page.
        assertEquals(Stage.MEET, FirstRunSetup.stage(signedIn = false, handsSeen = false, handsPossible = false, welcomeSeen = true))
    }

    @Test
    fun `there is no source page and no model page`() {
        // Signing in used to lead to "which model answers" and "choose models". Both are gone:
        // the model is on the laptop, so a signed-in phone goes straight on to Hands.
        assertEquals(Stage.HANDS, FirstRunSetup.stage(signedIn = true, handsSeen = false, handsPossible = true))
        assertEquals(Stage.MEET, FirstRunSetup.stage(signedIn = true, handsSeen = true, handsPossible = true))
    }

    @Test
    fun `a sign-in that created the account is followed by the password page`() {
        // owed once; answered (or skipped) once
        assertEquals(Stage.PASSWORD, FirstRunSetup.stage(signedIn = true, handsSeen = false, handsPossible = true, fresh = true, passwordAnswered = false))
        assertEquals(Stage.HANDS, FirstRunSetup.stage(signedIn = true, handsSeen = false, handsPossible = true, fresh = true, passwordAnswered = true))
        // an existing account signing in again does not see it
        assertEquals(Stage.HANDS, FirstRunSetup.stage(signedIn = true, handsSeen = false, handsPossible = true, fresh = false, passwordAnswered = false))
        // never before the sign-in itself
        assertEquals(Stage.WELCOME, FirstRunSetup.stage(signedIn = false, handsSeen = false, handsPossible = true, fresh = true, passwordAnswered = false))
        assertEquals(0, FirstRunSetup.dot(Stage.PASSWORD))
    }

    @Test
    fun `the three dots - the password page folds into the first`() {
        assertEquals(0, FirstRunSetup.dot(Stage.WELCOME))
        assertEquals(0, FirstRunSetup.dot(Stage.PASSWORD))
        assertEquals(1, FirstRunSetup.dot(Stage.HANDS))
        assertEquals(2, FirstRunSetup.dot(Stage.MEET))
    }
}
