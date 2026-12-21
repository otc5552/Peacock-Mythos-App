package io.github.peacockmythos.backup

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * #562: a phone with no backup destination must still be able to produce a
 * package, because that is the only way chats and generated files leave the app
 * before an uninstall. The rule is small and this pins it: everything the
 * button needs is "something selected, and the passphrase valid when encryption
 * is on" — a destination is no longer part of it.
 */
class BackupStartRuleTest {

    @Test
    fun `runs with nothing selected only while it is already running`() {
        // Stopping a run must never be blocked by the start-time requirements.
        assertTrue(BackupStartRule.enabled(running = true, selectedCategories = 0, passphraseValid = false))
        assertFalse(BackupStartRule.enabled(running = false, selectedCategories = 0, passphraseValid = true))
    }

    @Test
    fun `a selection with a valid passphrase is enough, destination or not`() {
        assertTrue(BackupStartRule.enabled(running = false, selectedCategories = 1, passphraseValid = true))
        assertTrue(BackupStartRule.enabled(running = false, selectedCategories = 7, passphraseValid = true))
    }

    @Test
    fun `an unencrypted run has no passphrase to be valid, and still starts`() {
        // The screen passes passphraseValid = true when encryption is off, so
        // this is the plain case a person with no destination actually hits.
        assertTrue(BackupStartRule.enabled(running = false, selectedCategories = 3, passphraseValid = true))
    }

    @Test
    fun `an invalid passphrase still blocks a fresh run`() {
        assertFalse(BackupStartRule.enabled(running = false, selectedCategories = 3, passphraseValid = false))
    }

    @Test
    fun `the package needs the export row exactly when there is no destination`() {
        assertTrue(BackupStartRule.needsLocalExport(enabledDestinations = 0))
        assertFalse(BackupStartRule.needsLocalExport(enabledDestinations = 1))
        assertFalse(BackupStartRule.needsLocalExport(enabledDestinations = 3))
    }
}
