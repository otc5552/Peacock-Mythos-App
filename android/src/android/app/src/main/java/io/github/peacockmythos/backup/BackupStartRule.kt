package io.github.peacockmythos.backup

/**
 * When the backup screen's primary action may run (#562).
 *
 * A package with nowhere to go used to be refused outright: Start Backup stayed
 * disabled until a destination existed, because a package that lives only inside
 * the app dies with the app it exists to protect. The reasoning holds for a run
 * that only delivers — but it also left the phone unable to produce a file at
 * all, so a person about to uninstall could not take their chats with them.
 *
 * The action now runs with no destination, and the package is handed to the
 * share sheet or a save-as instead. The destination warning stays on screen, and
 * the export row is what makes the run worth starting without one.
 *
 * Kept apart from the composable so the rule is testable without a screen.
 */
object BackupStartRule {

    /** Whether Start Backup (or Stop, while running) is enabled. */
    fun enabled(running: Boolean, selectedCategories: Int, passphraseValid: Boolean): Boolean =
        running || (selectedCategories > 0 && passphraseValid)

    /** True when the run leaves the package on the phone for the person to move out. */
    fun needsLocalExport(enabledDestinations: Int): Boolean = enabledDestinations == 0
}
