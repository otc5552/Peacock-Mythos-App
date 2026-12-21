package io.github.peacockmythos.guard

/**
 * Which shell commands are inspection and which are not, on the phone.
 *
 * A gate that asks about `ls` is a gate the user switches off, and then nothing is gated at all.
 * A command that only looks at things runs; anything that writes, deletes, installs, elevates or
 * reaches the network keeps its card. The rule is deliberately conservative: anything this cannot
 * classify with certainty keeps its card, because a card the user did not need costs a tap and a
 * command that slipped through costs the machine.
 *
 * This mirrors the runtime's `peacock_mythos/sentinel/read_only.py`, so the phone and the laptop
 * agree about what "read-only" means.
 */
object ReadOnlyShell {
    /** Where the user's answer lives: true (the default) means inspection runs without a card. */
    private const val PREFS = "peacock_guard"
    private const val KEY = "read_only_shell_auto"

    /** Whether a read-only command runs without asking. Default on; the Settings switch turns it off. */
    fun enabled(context: android.content.Context): Boolean =
        context.getSharedPreferences(PREFS, android.content.Context.MODE_PRIVATE)
            .getBoolean(KEY, true)

    fun setEnabled(context: android.content.Context, enabled: Boolean) {
        context.getSharedPreferences(PREFS, android.content.Context.MODE_PRIVATE)
            .edit().putBoolean(KEY, enabled).apply()
    }

    /** Commands that only read. Anything not in this set - or not recognised at all - asks. */
    private val READ_VERBS = setOf(
        "ls", "cat", "head", "tail", "wc", "grep", "rg", "egrep", "fgrep", "find", "file", "stat",
        "pwd", "du", "df", "tree", "realpath", "readlink", "basename", "dirname", "sort", "uniq",
        "cut", "tr", "diff", "cmp", "md5sum", "sha256sum", "which", "type", "env", "date", "whoami",
        "echo", "printf", "jq", "nl", "less", "more", "column", "tac", "strings", "od", "xxd",
    )

    /** `git` subcommands that only read; push, commit, checkout -b and the rest ask. */
    private val GIT_READ = setOf(
        "status", "diff", "log", "show", "branch", "remote", "blame", "describe", "rev-parse",
        "ls-files",
    )

    /** Anything anywhere in the command that can write, delete, install, elevate or egress. */
    private val ALWAYS_ASK = Regex(
        "(^|[^A-Za-z0-9_-])(" +
            "rm|rmdir|mv|cp|dd|mkdir|touch|chmod|chown|chgrp|ln|tee|truncate|shred|install|" +
            "curl|wget|nc|ncat|netcat|ssh|scp|sftp|rsync|ftp|telnet|ping|dig|nslookup|" +
            "sudo|su|doas|pkexec|" +
            "pip|pip3|uv|npm|pnpm|yarn|apt|apt-get|apk|dnf|yum|brew|cargo|go|make|cmake|" +
            "python|python3|node|bash|sh|zsh|source|eval|exec|xargs|" +
            "systemctl|service|crontab|mount|umount|kill|pkill|reboot|shutdown" +
            ")([^A-Za-z0-9_-]|$)",
    )

    /** The project's own test command, and nothing else that starts with `python`. */
    private val PYTEST = Regex("^(\\./)?(\\.venv/bin/|venv/bin/)?python3? -m pytest\\b[^;|&<>`$]*$")

    /** A redirection into a file writes; `2>&1` and `>/dev/null` only move output around. */
    private val WRITE_REDIRECT = Regex(">\\s*(?!&|/dev/null)")
    private val FORBIDDEN = Regex("(`|\\$\\(|\\bxargs\\b|-delete\\b|-exec\\b|--output\\b|\\bcurl\\b|\\bwget\\b)")

    private fun stripNoise(segment: String): String =
        segment.replace(Regex("2>&1|>\\s*/dev/null"), "").trim()

    private fun isReadOnlySegment(segment: String): Boolean {
        val clean = stripNoise(segment)
        if (clean.isEmpty()) return true
        if (PYTEST.matches(clean)) return true
        val parts = clean.split(Regex("\\s+"))
        val verb = parts.first()
        if (verb == "git") return parts.size > 1 && parts[1] in GIT_READ
        if (verb == "sed") {
            val printsOnly = parts.drop(1).any { it.startsWith("-n") }
            val editsInPlace = parts.drop(1).any { it.startsWith("-i") }
            return printsOnly && !editsInPlace
        }
        return verb in READ_VERBS
    }

    /**
     * True only when the whole command inspects and cannot write, delete, install or egress.
     * [command] is the exact text that would run; a blank command is not read-only.
     */
    fun isReadOnly(command: String): Boolean {
        if (command.isBlank()) return false
        if (FORBIDDEN.containsMatchIn(command) || WRITE_REDIRECT.containsMatchIn(command)) return false
        val parts = command.split(Regex("\\|\\||&&|[;|\\n]")).map(::stripNoise)
        // The test command counts as inspection even though its verb is `python`, which on its own
        // is a way to run anything and asks. Its output may be piped into another read-only command.
        if (parts.any { PYTEST.matches(it) } &&
            parts.all { PYTEST.matches(it) || isReadOnlySegment(it) }
        ) {
            return true
        }
        if (ALWAYS_ASK.containsMatchIn(command)) return false
        return parts.all(::isReadOnlySegment)
    }
}
