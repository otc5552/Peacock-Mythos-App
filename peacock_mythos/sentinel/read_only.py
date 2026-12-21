"""Which shell commands are inspection and which are not.

A gate that asks about ``ls`` is a gate the user switches off, and then nothing is gated at all.
This module answers one question for the policy engine: does this command only look at things?

It is deliberately conservative. A command counts as read-only only when every part of it, split
on pipes and on ``&&``/``;``/newlines, starts with a verb from the inspection list, and the whole
command carries no redirection into a file, no command substitution, no ``xargs``, no ``find
-exec``/``-delete`` and no other way of writing, deleting, installing or reaching the network.
Anything this module is unsure about is not read-only, and keeps its card.
"""

from __future__ import annotations

import re

# Commands that only read. Anything else - including anything this list has not heard of - asks.
_READ_VERBS = frozenset(
    {
        "ls",
        "cat",
        "head",
        "tail",
        "wc",
        "grep",
        "rg",
        "egrep",
        "fgrep",
        "find",
        "file",
        "stat",
        "pwd",
        "du",
        "df",
        "tree",
        "realpath",
        "readlink",
        "basename",
        "dirname",
        "sort",
        "uniq",
        "cut",
        "tr",
        "diff",
        "cmp",
        "md5sum",
        "sha256sum",
        "which",
        "type",
        "env",
        "date",
        "whoami",
        "echo",
        "printf",
        "jq",
        "nl",
        "less",
        "more",
        "column",
        "tac",
        "strings",
        "od",
        "xxd",
    }
)
# `git` subcommands that only read; `git push`, `git commit`, `git checkout -b` and the rest ask.
_GIT_READ = frozenset(
    {
        "status",
        "diff",
        "log",
        "show",
        "branch",
        "remote",
        "blame",
        "describe",
        "rev-parse",
        "ls-files",
    }
)
# Anything anywhere in the command that can write, delete, install, elevate or reach the network.
_ALWAYS_ASK = re.compile(
    r"(^|[^A-Za-z0-9_-])("
    r"rm|rmdir|mv|cp|dd|mkdir|touch|chmod|chown|chgrp|ln|tee|truncate|shred|install|"
    r"curl|wget|nc|ncat|netcat|ssh|scp|sftp|rsync|ftp|telnet|ping|dig|nslookup|"
    r"sudo|su|doas|pkexec|"
    r"pip|pip3|uv|npm|pnpm|yarn|apt|apt-get|apk|dnf|yum|brew|cargo|go|make|cmake|"
    r"python|python3|node|bash|sh|zsh|source|eval|exec|xargs|"
    r"systemctl|service|crontab|mount|umount|kill|pkill|reboot|shutdown"
    r")([^A-Za-z0-9_-]|$)"
)
# The project's own test command, and nothing else that starts with `python`.
_PYTEST = re.compile(r"^(\./)?(\.venv/bin/|venv/bin/)?python3? -m pytest\b[^;|&<>`$]*$")
# A redirection into a file writes; ``2>&1`` and ``>/dev/null`` only move output around.
_WRITE_REDIRECT = re.compile(r">\s*(?!&|/dev/null)")
_FORBIDDEN_PATTERNS = re.compile(
    r"(`|\$\(|\bxargs\b|-delete\b|-exec\b|--output\b|\bcurl\b|\bwget\b)"
)


def _strip_noise(segment: str) -> str:
    # ``2>&1`` and ``>/dev/null`` move output around without writing a file
    return re.sub(r"2>&1|>\s*/dev/null", "", segment).strip()


def _is_read_only_segment(segment: str) -> bool:
    segment = _strip_noise(segment)
    if not segment:
        return True
    if _PYTEST.match(segment):
        return True
    parts = segment.split()
    verb = parts[0]
    if verb == "git":
        return len(parts) > 1 and parts[1] in _GIT_READ
    if verb == "sed":
        # only printing a range; `sed -i` edits in place
        return any(p.startswith("-n") for p in parts[1:]) and not any(
            p.startswith("-i") for p in parts[1:]
        )
    return verb in _READ_VERBS


def is_read_only(command: str) -> bool:
    """True only when the whole command inspects and cannot write, delete, install or egress."""
    if not command or not command.strip():
        return False
    if _FORBIDDEN_PATTERNS.search(command) or _WRITE_REDIRECT.search(command):
        return False
    parts = [_strip_noise(seg) for seg in re.split(r"\|\||&&|[;|\n]", command)]
    # The test command counts as inspection even though its verb is `python`, which on its own is a
    # way to run anything and asks. Its output may be piped into another read-only command.
    if any(_PYTEST.match(seg) for seg in parts) and all(
        _PYTEST.match(seg) or _is_read_only_segment(seg) for seg in parts
    ):
        return True
    if _ALWAYS_ASK.search(command):
        return False
    return all(_is_read_only_segment(seg) for seg in parts)
