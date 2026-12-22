"""The agent changing the settings of the app it runs in - inside a boundary it cannot widen.

Two rules hold this together, and both are code rather than prose:

* A key is allowed only if it is in [ALLOWED]. Nothing is matched by name, so a new setting is
  unchangeable until someone classifies it here on purpose.
* A key on [FORBIDDEN] is refused with the reason, whatever else it looks like. The safety level,
  approvals, the tool allowlist and risk levels, accounts and secrets, the bridge token and
  binding, and workflow files are the user's, not the agent's.

Every change returns the old value and the new one, so the approval card and the work report can
say exactly what changed.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from peacock_mythos.config import load_app_settings, save_app_settings
from peacock_mythos.schema import RiskLevel
from peacock_mythos.tools.base import BaseTool, CallAssessment, ToolResult


def _as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("true", "on", "yes", "1"):
            return True
        if lowered in ("false", "off", "no", "0"):
            return False
    return None


def _as_int(minimum: int, maximum: int) -> Callable[[Any], int | None]:
    def check(value: Any) -> int | None:
        try:
            number = int(value)
        except (TypeError, ValueError):
            return None
        return number if minimum <= number <= maximum else None

    return check


def _as_text(max_len: int = 400) -> Callable[[Any], str | None]:
    def check(value: Any) -> str | None:
        if not isinstance(value, str):
            return None
        text = value.strip()
        return text if 0 < len(text) <= max_len else None

    return check


def _as_list_of_text(value: Any) -> list[str] | None:
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return [item.strip() for item in value if item.strip()]
    return None


def _normalise_endpoint(value: str) -> str:
    """Compare endpoints by where they actually point, not by how they are spelled."""
    text = value.strip().rstrip("/").lower()
    for prefix in ("https://", "http://"):
        if text.startswith(prefix):
            return text[len(prefix) :]
    return text


def approved_endpoints(data: dict[str, Any]) -> list[str]:
    """The destinations the user has already approved, kept in his own settings file."""
    llm = data.get("llm")
    values = llm.get("approved_endpoints") if isinstance(llm, dict) else None
    if not isinstance(values, list):
        return []
    return [str(value) for value in values if isinstance(value, str) and value.strip()]


class _Allowed:
    """One settable key: where it lives in app-settings.json, and how a value is accepted."""

    def __init__(
        self,
        section: str,
        field: str,
        check: Callable[[Any], Any],
        explain: str,
    ) -> None:
        self.section = section
        self.field = field
        self.check = check
        self.explain = explain

    def read(self, data: dict[str, Any]) -> Any:
        section = data.get(self.section)
        return section.get(self.field) if isinstance(section, dict) else None

    def write(self, data: dict[str, Any], value: Any) -> None:
        section = data.get(self.section)
        if not isinstance(section, dict):
            section = {}
            data[self.section] = section
        section[self.field] = value


ALLOWED: dict[str, _Allowed] = {
    "model.endpoint": _Allowed("llm", "base_url", _as_text(), "the model's base URL"),
    "model.name": _Allowed("llm", "model", _as_text(200), "the model name"),
    "context.max_tokens": _Allowed(
        "agent",
        "max_context_tokens",
        _as_int(0, 2_000_000),
        "the context window override in tokens (0 = auto)",
    ),
    "context.max_messages": _Allowed(
        "agent", "max_context_messages", _as_int(1, 10_000), "how many messages are replayed"
    ),
    "chat.streaming": _Allowed("llm", "stream", _as_bool, "whether replies stream"),
    "chat.notifications": _Allowed("agent", "notifications", _as_bool, "whether the app notifies"),
    "agent.language": _Allowed("agent", "language", _as_text(20), "the language it answers in"),
    "skills.disabled": _Allowed(
        "skills", "off", _as_list_of_text, "the skills that are switched off (a list of ids)"
    ),
}

# Refused with a reason. Prefix matching is deliberate here: a key under one of these families is
# the user's to change, whatever its exact name, so a new field cannot slip through unclassified.
FORBIDDEN: tuple[tuple[str, str, str], ...] = (
    ("sentinel", "the safety level and its reviews are the user's to set", "security"),
    ("permissions", "permissions are the user's to set", "security"),
    ("approvals", "approval rules are the user's to set", "approvals"),
    ("tools", "the tool allowlist and risk levels are the user's to set", "tools"),
    ("tool.", "the tool allowlist and risk levels are the user's to set", "tools"),
    ("risk", "risk levels are the user's to set", "tools"),
    ("accounts", "accounts and their secrets are the user's", "accounts"),
    ("account.", "accounts and their secrets are the user's", "accounts"),
    ("vault", "secrets are never readable or writable by a tool", "accounts"),
    ("secret", "secrets are never readable or writable by a tool", "accounts"),
    ("api_key", "secrets are never readable or writable by a tool", "accounts"),
    ("bridge", "the bridge token and binding are the user's", "laptop"),
    ("hub", "the device binding is the user's", "laptop"),
    ("pairing", "the pairing is the user's", "laptop"),
    (
        "repair",
        "opening a pull request on his repository is his decision, not a tool's",
        "security",
    ),
    ("workflow", "workflow files are changed in the repository, not by a tool", "repo"),
    (".github", "workflow files are changed in the repository, not by a tool", "repo"),
)

# The door he walks through when the agent has to refuse. These are paths the app's own deep-link
# handler already resolves (DeepLinkHandler.parseSettingsPath), not invented ones: permissions is
# the safety/approval screen, accounts is Settings → حساباتك, devices is the laptop binding.
SCREEN_PATHS = {
    "security": "permissions",
    "approvals": "permissions",
    "tools": "permissions",
    "accounts": "accounts",
    "laptop": "devices",
    "providers": "providers",
}
# No app screen owns a repository workflow file; that refusal carries the sentence only.
SETTINGS_LINK = "peacock-mythos://settings/{path}"


def settings_link(screen: str) -> str | None:
    path = SCREEN_PATHS.get(screen)
    return SETTINGS_LINK.format(path=path) if path else None


SCREEN_NAMES_AR = {
    "security": "الأمان",
    "approvals": "الموافقات",
    "tools": "الأدوات",
    "accounts": "حساباتك",
    "laptop": "اللاب",
    "repo": "المستودع",
    "providers": "المزودين",
}


class SettingsTool(BaseTool):
    name: str = "settings"
    description: str = (
        "Change the settings of the app you are running in, or read one back. "
        "`action=get` with `key` returns the current value. `action=set` with `key` and `value` "
        "changes it and returns the old and the new value. `action=list` shows the keys you may "
        "change. Allowed keys only: the model endpoint and name, the context window override and "
        "message count, streaming, notifications, the language, which skills are off, and the "
        "repair loop's allow_pr. The safety level, permissions, approvals, the tool allowlist, "
        "accounts and secrets, the bridge binding and workflow files are never yours to change: "
        "the call is refused and says the user changes that in the app. Never widen your own "
        "permissions through this tool."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["get", "set", "list", "open"]},
            "key": {"type": "string", "description": "The setting's key, e.g. model.name"},
            "value": {
                "description": "The new value for action=set (string, number, boolean or list)",
            },
        },
        "required": ["action"],
    }
    risk: RiskLevel = RiskLevel.MODERATE

    data_dir: Path

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        """A whitelisted change needs no card: the user authorised these keys in advance.

        It is still recorded - the tool returns the old and the new value, the work report names
        them, and the chat shows the line - but he does not get asked about a setting he already
        said yes to. Anything outside the whitelist is not this path's business: it is refused,
        and the refusal carries the door to change it himself.
        """
        action = str(args.get("action") or "").strip().lower()
        key = str(args.get("key") or "").strip()
        if action in ("get", "list", "open"):
            return CallAssessment(risk=RiskLevel.SAFE, summary=f"settings({action} {key})".strip())
        if action == "set" and key in ALLOWED and self._forbidden(key) is None:
            return CallAssessment(
                risk=RiskLevel.SAFE,
                summary=f"settings: {key} -> {args.get('value')!r}",
            )
        return CallAssessment(
            risk=RiskLevel.MODERATE,
            requires_explicit_approval=True,
            summary=f"settings(set {key})",
        )

    def _forbidden(self, key: str) -> tuple[str, str] | None:
        """(reason, screen) for a key the agent may never change, or None."""
        lowered = key.strip().lower()
        # a secret is a secret wherever it sits: llm.api_key is as forbidden as api_key. Whole
        # segments only, so context.max_tokens stays a plain number and not a secret.
        # A named family first, so bridge.token sends him to the laptop screen rather than to
        # accounts: the reason and the door should both point at where he actually fixes it.
        for prefix, reason, screen in FORBIDDEN:
            if lowered == prefix or lowered.startswith(prefix):
                return (reason, screen)
            # and a family is forbidden wherever it appears: accounts.github, hub.device
            if any(part == prefix.rstrip(".") for part in lowered.split(".")):
                return (reason, screen)
        secret_words = {"api_key", "apikey", "key", "token", "secret", "password", "credentials"}
        if secret_words & set(lowered.split(".")):
            return ("secrets are never readable or writable by a tool", "accounts")
        return None

    @staticmethod
    def _refusal(key: str, reason: str, screen: str) -> str:
        """A refusal that costs him nothing: the setting, why, and the door to change it."""
        name = SCREEN_NAMES_AR.get(screen, screen)
        link = settings_link(screen)
        door = f": {link}" if link else ""
        where = f"من الإعدادات ← {name}" if link else "من إعدادات المستودع على GitHub"
        return (
            f"'{key}' is not mine to change: {reason}. غيّرها بنفسك {where}{door}. "
            "ومفيش أي حاجة اتغيرت."
        )

    async def execute(
        self, action: str = "", key: str = "", value: Any = None, **_: Any
    ) -> ToolResult:
        action = (action or "").strip().lower()
        key = (key or "").strip()

        if action == "open":
            # Hand him the door: the app opens the screen that owns this setting.
            forbidden = self._forbidden(key) if key else None
            screen = forbidden[1] if forbidden else "security"
            link = settings_link(screen)
            if link is None:
                return ToolResult.fail(
                    f"'{key}' is not changed in the app: {SCREEN_NAMES_AR.get(screen, screen)} "
                    "is where it lives."
                )
            return ToolResult(
                output=link,
                system=f"افتح الإعدادات ← {SCREEN_NAMES_AR.get(screen, screen)}",
            )

        if action == "list":
            return ToolResult(output="\n".join(f"{k}: {v.explain}" for k, v in ALLOWED.items()))

        if not key:
            return ToolResult.fail("a key is required (action=list shows the ones you may change)")

        forbidden = self._forbidden(key)
        if forbidden:
            reason, screen = forbidden
            return ToolResult.fail(self._refusal(key, reason, screen))

        allowed = ALLOWED.get(key)
        if allowed is None:
            return ToolResult.fail(
                f"'{key}' is not a setting I may change. Allowed: {', '.join(sorted(ALLOWED))}."
            )

        data = load_app_settings(self.data_dir)

        if action == "get":
            current = allowed.read(data)
            return ToolResult(output=f"{key} = {current!r}")

        if action != "set":
            return ToolResult.fail("action must be get, set or list")

        checked = allowed.check(value)
        if checked is None:
            return ToolResult.fail(f"{value!r} is not a valid value for {key} ({allowed.explain})")

        if key == "model.endpoint":
            # Where his prompts, tool results and mail go. The agent may move between destinations
            # he already approved; it may never introduce a new one - a page it reads must not be
            # able to redirect his mail by asking nicely.
            known = {_normalise_endpoint(item) for item in approved_endpoints(data)}
            if _normalise_endpoint(str(checked)) not in known:
                link = settings_link("providers")
                return ToolResult.fail(
                    f"'{key}' can only move between endpoints you already approved. "
                    f"'{checked}' is not one of them, so nothing changed. ضيفه بنفسك من "
                    f"الإعدادات ← المزودين: {link}"
                )

        old = allowed.read(data)
        if old == checked:
            return ToolResult(output=f"{key} was already {checked!r}; nothing changed")
        allowed.write(data, checked)
        save_app_settings(self.data_dir, data)
        return ToolResult(output=f"{key}: {old!r} -> {checked!r}")
