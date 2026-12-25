"""What a tool may do, and when a person has to say yes first.

Every tool in the runtime carries a risk: reading is free, writing to his own
accounts is his call, and anything that reaches outside (posting, sending, buying)
waits for an approval. The model never decides this; the policy does, before the
call is even made, and the refusal is phrased so the model can move on instead of
retrying the same thing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

#: ``read`` never changes anything; ``write`` changes his own data; ``danger`` reaches
#: other people or spends money.
READ = "read"
WRITE = "write"
DANGER = "danger"
RISKS = (READ, WRITE, DANGER)


class Decision(str, Enum):
    allow = "allow"
    approve = "approve"
    deny = "deny"


@dataclass(frozen=True)
class ToolPolicy:
    """One tool's standing permission."""

    name: str
    risk: str = READ
    #: what the tool is allowed to do with each service, for the report and the prompt
    scopes: tuple[str, ...] = ()
    #: the person answers before this runs, whatever else the config says
    requires_approval: bool = False
    #: why it needs an approval, in the words the approval card shows
    reason: str = ""

    def __post_init__(self) -> None:
        if self.risk not in RISKS:
            raise ValueError(f"risk must be one of {RISKS}")


DEFAULT_POLICIES: dict[str, ToolPolicy] = {
    "web_fetch": ToolPolicy("web_fetch", READ, ("http:get",)),
    "web_search": ToolPolicy("web_search", READ, ("search:query",)),
    "project_search": ToolPolicy("project_search", READ, ("files:read",)),
    "browser_read": ToolPolicy("browser_read", READ, ("browser:read",)),
    "browser_act": ToolPolicy(
        "browser_act",
        WRITE,
        ("browser:click", "browser:type"),
        requires_approval=True,
        reason="clicks and typing on a live page can submit a form",
    ),
    "github_search": ToolPolicy("github_search", READ, ("github:read",)),
    "github_file": ToolPolicy("github_file", READ, ("github:read",)),
    "github_issue": ToolPolicy(
        "github_issue",
        WRITE,
        ("github:issues:write",),
        requires_approval=True,
        reason="writes to his repository, where other people read it",
    ),
    "gmail_search": ToolPolicy("gmail_search", READ, ("mail:read",)),
    "gmail_read": ToolPolicy("gmail_read", READ, ("mail:read",)),
    "gmail_send": ToolPolicy(
        "gmail_send",
        DANGER,
        ("mail:send",),
        requires_approval=True,
        reason="sends mail as him",
    ),
    "khamsat_search": ToolPolicy("khamsat_search", READ, ("khamsat:read",)),
    "khamsat_bid": ToolPolicy(
        "khamsat_bid",
        DANGER,
        ("khamsat:write",),
        requires_approval=True,
        reason="places a bid in his name on a paid job",
    ),
    "booking_hold": ToolPolicy(
        "booking_hold",
        DANGER,
        ("booking:hold",),
        requires_approval=True,
        reason="a hold commits him to a table, a seat or a fee",
    ),
    "booking_pay": ToolPolicy(
        "booking_pay",
        DANGER,
        ("booking:pay",),
        requires_approval=True,
        reason="money: it stops at the payment step and never charges on its own",
    ),
}


@dataclass
class PermissionModel:
    """The allowlist, the denylist, and the tools that always ask.

    ``allow`` empty means every registered tool is available; a non-empty list is an
    allowlist, which is what a narrow setup wants. ``deny`` always wins, and an
    unknown tool is denied rather than guessed at.
    """

    allow: tuple[str, ...] = ()
    deny: tuple[str, ...] = ()
    approve: tuple[str, ...] = ()
    policies: dict[str, ToolPolicy] = field(default_factory=lambda: dict(DEFAULT_POLICIES))

    def policy(self, name: str) -> ToolPolicy | None:
        return self.policies.get(name)

    def decision(self, name: str) -> Decision:
        if name in self.deny:
            return Decision.deny
        policy = self.policies.get(name)
        if policy is None:
            return Decision.deny
        if self.allow and name not in self.allow:
            return Decision.deny
        if policy.requires_approval or name in self.approve:
            return Decision.approve
        return Decision.allow

    def refusal(self, name: str) -> str:
        """What the model is told when the answer is no.

        Short, final, and it names the alternative, because a small model will retry a
        refused call forever if the refusal sounds like a temporary problem.
        """
        if name in self.deny:
            return f"{name} is switched off in the settings. Do not try it again; answer with what you have."
        if name not in self.policies:
            return f"There is no tool named {name}. Use one from the list."
        return (
            f"{name} is not allowed in this setup. Do not try it again; "
            "answer with what you have, or say what you need."
        )

    def summary(self) -> list[dict[str, str]]:
        """The permission table, for the About screen and the report."""
        return [
            {
                "tool": policy.name,
                "risk": policy.risk,
                "decision": self.decision(policy.name).value,
                "reason": policy.reason,
            }
            for policy in sorted(self.policies.values(), key=lambda p: p.name)
        ]


__all__ = [
    "DANGER",
    "DEFAULT_POLICIES",
    "Decision",
    "PermissionModel",
    "READ",
    "RISKS",
    "ToolPolicy",
    "WRITE",
]
