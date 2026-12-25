"""The tool runtime's settings: one file, read at startup, nothing held in memory.

``toolrt.json`` is the whole system's state. It names the model, where the server
listens, what the runtime may do to a call, where the logs go, and how the process
comes back after a reboot. Nothing here depends on a previous run: delete the file
and the defaults below rebuild it.

The name in ``model_name`` is what the app shows. ``base_model`` and ``license`` are
the attribution the licence asks for; the app's About screen reads them from here so
the notice has exactly one home.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

CONFIG_NAME = "toolrt.json"
ENV_CONFIG_PATH = "PEACOCK_MYTHOS_TOOLRT_CONFIG"
#: Where a Windows install keeps it: one file for the service, the app and the logs.
PROGRAM_DATA_DIR = Path("C:/ProgramData/Mythos")

Autostart = Literal["service", "task", "startup"]


class ToolRuntimeConfig(BaseModel):
    """Every knob the runtime has. Defaults are the ones the design settled on."""

    # what the app calls the model, and the attribution under it
    model_name: str = "Mythos Peacock 4.5"
    base_model: str = "Gemma 4 12B"
    license: str = "Apache-2.0"

    # the local server (llama-server), never the public internet
    base_url: str = "http://127.0.0.1:9931"
    api_key: str = ""
    model_path: str = ""
    host: str = "127.0.0.1"
    port: int = 9931
    ctx_size: int = 32768
    #: f16 unless someone has a reason: llama.cpp warns that heavy KV quantization
    #: degrades tool calling, which is the one thing this runtime exists to fix.
    kv_cache_type: str = "f16"
    parallel: int = 1
    extra_server_args: list[str] = Field(default_factory=list)

    # sampling the model card asks for
    temperature: float = 1.0
    top_p: float = 0.95
    top_k: int = 64
    max_tokens: int = 1024

    # the call loop
    max_retries: int = 2
    max_steps: int = 6
    tool_limit: int = 12
    few_shot_per_tool: int = 1
    request_timeout: float = 120.0
    tool_timeout: float = 30.0
    #: tools that never run without an explicit approval, whatever the app says
    deny_tools: list[str] = Field(
        default_factory=lambda: ["shell", "computer_task", "phone_task", "delegate"]
    )
    #: a non-empty list is an allowlist: only these tools exist for the model
    allow_tools: list[str] = Field(default_factory=list)
    #: tools that always ask first, on top of the ones the policy already asks about
    approve_tools: list[str] = Field(default_factory=list)

    # the runtime's own endpoint (the app and the phone talk to this, not the server)
    runtime_host: str = "127.0.0.1"
    runtime_port: int = 8787
    runtime_token: str = ""

    # the same-WiFi path, for when the internet is off and Tailscale cannot help
    lan_enabled: bool = True
    lan_port: int = 8791
    lan_discovery_port: int = 8790
    lan_token: str = ""
    lan_name: str = ""

    # where the trace goes; one JSONL file per day
    log_dir: str = "logs/toolrt"
    log_prompts: bool = False

    # the knowledge pack: one page per tool, retrieved before the model chooses
    knowledge: bool = True
    knowledge_dir: str = ""  # empty: the pack that ships with the package
    knowledge_k: int = 4
    knowledge_budget: int = 1800
    #: project folders the local file search may read; empty means it is switched off
    project_roots: list[str] = Field(default_factory=list)
    project_max_files: int = 4000

    # credentials: a {{vault:NAME}} placeholder is resolved at call time and never
    # reaches the model's context. An empty value means that tool says what is missing.
    github_token: str = "{{vault:GitHub token}}"
    gmail_user: str = ""
    gmail_app_password: str = "{{vault:Email IMAP app password}}"
    gmail_imap_host: str = "imap.gmail.com"
    gmail_smtp_host: str = "smtp.gmail.com"
    khamsat_base_url: str = "https://khamsat.com"
    # money: labels only, such as "card ending 4321". A full number never goes in this
    # file. Empty means every purchase stops at the payment step, which is the state he
    # is in today: no working card, so the runtime says so instead of pretending.
    payment_methods: list[str] = Field(default_factory=list)
    payment_currency: str = "EGP"
    khamsat_user_agent: str = "PeacockMythos/1.0 (+https://github.com/nano-muse/nanoMuse)"

    # how it comes back after a reboot
    autostart: Autostart = "service"
    service_name: str = "MythosPeacock45"
    health_path: str = "/health"
    health_interval: float = 10.0
    health_timeout: float = 5.0
    restart_delay: float = 3.0
    max_restarts: int = 20

    @field_validator("kv_cache_type")
    @classmethod
    def _kv(cls, value: str) -> str:
        allowed = {"f16", "bf16", "q8_0", "q5_1", "q5_0", "q4_1", "q4_0"}
        if value not in allowed:
            raise ValueError(f"kv_cache_type must be one of {sorted(allowed)}")
        return value

    @field_validator("max_retries", "max_steps", "tool_limit")
    @classmethod
    def _non_negative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("must be zero or more")
        return value

    # ---------------------------------------------------------------- paths and command

    def log_path(self, day: str) -> Path:
        return Path(self.log_dir).expanduser() / f"{day}.jsonl"

    def server_argv(self, executable: str = "llama-server") -> list[str]:
        """The llama-server command this config describes.

        The supervisor runs exactly this, so the flags in the design (f16 KV, the
        model's own chat template, an API key) are the flags in the file, not a
        second copy in a script.
        """
        argv = [
            executable,
            "--model",
            self.model_path,
            "--host",
            self.host,
            "--port",
            str(self.port),
            "--ctx-size",
            str(self.ctx_size),
            "--cache-type-k",
            self.kv_cache_type,
            "--cache-type-v",
            self.kv_cache_type,
            "--parallel",
            str(self.parallel),
            "--jinja",
        ]
        if self.api_key:
            argv += ["--api-key", self.api_key]
        argv += list(self.extra_server_args)
        return argv

    def health_url(self) -> str:
        return self.base_url.rstrip("/") + self.health_path

    def chat_url(self) -> str:
        return self.base_url.rstrip("/") + "/v1/chat/completions"


def default_path() -> Path:
    """Where the file lives: the env override, else ProgramData on Windows, else config/."""
    override = os.environ.get(ENV_CONFIG_PATH)
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        return PROGRAM_DATA_DIR / CONFIG_NAME
    return Path("config") / CONFIG_NAME


def load_config(path: str | Path | None = None) -> ToolRuntimeConfig:
    """Read the file, or the defaults when there is none yet.

    A missing file is not an error: the first run of the app on a fresh machine gets
    the defaults, and the Windows installer writes the real one.
    """
    target = Path(path).expanduser() if path else default_path()
    if not target.exists():
        return ToolRuntimeConfig()
    data: dict[str, Any] = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{target} must hold a JSON object")
    return ToolRuntimeConfig(**data)


def save_config(config: ToolRuntimeConfig, path: str | Path | None = None) -> Path:
    """Write the whole config back, so a hand edit and a code change look the same."""
    target = Path(path).expanduser() if path else default_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(config.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


__all__ = [
    "CONFIG_NAME",
    "ENV_CONFIG_PATH",
    "PROGRAM_DATA_DIR",
    "ToolRuntimeConfig",
    "default_path",
    "load_config",
    "save_config",
]
