"""The tool runtime's settings: one file, read at startup, nothing held in memory.

``toolrt.json`` is the whole system's state. It names the model, where the server
listens, what the runtime may do to a call, where the logs go, and how the process
comes back after a reboot. Nothing here depends on a previous run: delete the file
and the defaults below rebuild it.

The name in ``model_name`` is what the app shows: one name, "Peacock Mythos", for the
whole runtime. Two models sit under it, each with its own job: a general one that is
good at tool calls, and a coding one. Which one answers is the router's decision, and
nobody is asked to choose. ``base_model``, ``license`` and the per-model
``source_repo`` are the attribution the licences ask for; the About screen reads them
from here so the notice has exactly one home.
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
ModelKey = Literal["general", "code"]


class ModelSpec(BaseModel):
    """One model the runtime can load: what it is, where it lives, how it starts.

    ``key`` is internal. Nothing here is ever shown as a model name: the app shows
    :attr:`ToolRuntimeConfig.model_name`, one name for both, and the base model and
    licence are attribution, read by the About screen and the notice file.
    """

    key: str
    base_model: str
    license: str = "Apache-2.0"
    #: where a pull fetches it from: a Hugging Face repo and the file inside it
    source_repo: str = ""
    source_file: str = ""
    model_path: str = ""
    #: what the file should weigh; a pull checks it before the rename
    size_bytes: int = 0
    sha256: str = ""
    port: int = 9931
    ctx_size: int = 32768
    kv_cache_type: str = "f16"
    parallel: int = 1
    extra_args: list[str] = Field(default_factory=list)
    #: what it needs while loaded, for the memory plan and the docs
    resident_bytes: int = 0
    purpose: str = "general"


class CodeModel(BaseModel):
    """The coding model: same runtime, its own server, its own port.

    Mellum2.1 is a mixture of experts, so the flag that makes it fit a small card is
    ``--n-cpu-moe``: the expert weights stay in system memory and only the rest goes
    to the GPU. ``-ncmoe`` takes a layer count; 99 is "all of them", which is what a
    4 GB card needs. Lower it if the machine has a bigger card and the extra speed
    matters.
    """

    base_model: str = "Mellum2.1 12B-A2.5B Thinking"
    license: str = "Apache-2.0"
    source_repo: str = "JetBrains/Mellum2.1-12B-A2.5B-Thinking-GGUF"
    source_file: str = "Mellum2.1-12B-A2.5B-Thinking-Q4_K_M.gguf"
    model_path: str = ""
    size_bytes: int = 8_100_000_000
    sha256: str = ""
    port: int = 9932
    ctx_size: int = 32768
    kv_cache_type: str = "f16"
    extra_args: list[str] = Field(default_factory=lambda: ["-ngl", "99", "-ncmoe", "99"])
    #: 8.1 GB of weights plus about a gigabyte of KV cache at 32K
    resident_bytes: int = 9_000_000_000
    #: the sampling the model's card asks for, per model rather than global
    temperature: float = 0.6
    top_p: float = 0.95
    top_k: int = 20
    max_tokens: int = 2048


class RouterConfig(BaseModel):
    """How a request picks a model: deterministic, explainable, and overridable.

    First match wins and the rule that matched is logged with the decision, so a
    surprising answer can be traced to one line instead of a guess. ``force`` is the
    override: "general" or "code", empty means decide normally.
    """

    enabled: bool = True
    force: str = ""
    #: a fenced block tagged with one of these is code
    code_languages: list[str] = Field(
        default_factory=lambda: [
            "python",
            "py",
            "js",
            "javascript",
            "ts",
            "typescript",
            "kotlin",
            "kt",
            "java",
            "go",
            "rust",
            "rs",
            "c",
            "cpp",
            "c++",
            "cs",
            "csharp",
            "rb",
            "ruby",
            "php",
            "swift",
            "sql",
            "sh",
            "bash",
            "shell",
            "yaml",
            "yml",
            "toml",
            "dockerfile",
            "gradle",
            "html",
            "css",
            "json",
            "xml",
        ]
    )
    #: a file name ending like this is code
    code_extensions: list[str] = Field(
        default_factory=lambda: [
            ".py",
            ".js",
            ".mjs",
            ".ts",
            ".tsx",
            ".jsx",
            ".kt",
            ".kts",
            ".java",
            ".go",
            ".rs",
            ".c",
            ".h",
            ".cpp",
            ".hpp",
            ".cs",
            ".rb",
            ".php",
            ".swift",
            ".sql",
            ".sh",
            ".gradle",
            ".toml",
            ".yml",
            ".yaml",
        ]
    )
    #: words that ask for code work, in English and in Arabic
    code_words: list[str] = Field(
        default_factory=lambda: [
            "code",
            "function",
            "class",
            "refactor",
            "debug",
            "compile",
            "stacktrace",
            "unit test",
            "endpoint",
            "regex",
            "api client",
            "كود",
            "برمج",
            "برمجة",
            "صلح",
            "إصلاح",
            "عدل",
            "ريفاكتور",
            "دالة",
            "كلاس",
            "كومبايل",
            "ديبج",
            "اختبار",
        ]
    )
    #: a dump of a compiler or a runtime error is code, whatever else the request says
    error_markers: list[str] = Field(
        default_factory=lambda: [
            "traceback (most recent call last)",
            "syntaxerror",
            "typeerror",
            "modulenotfounderror",
            "error ts",
            "at java.",
            "exception in thread",
            "gradle",
            "kotlinc",
            "npm err",
            "segmentation fault",
            "panic:",
        ]
    )


class ToolRuntimeConfig(BaseModel):
    """Every knob the runtime has. Defaults are the ones the design settled on."""

    # what the app calls the model, and the attribution under it. One name for the
    # whole runtime: a person never sees two models or picks one.
    model_name: str = "Peacock Mythos"
    base_model: str = "Gemma 4 12B"
    license: str = "Apache-2.0"
    #: where pulled model files live; empty means the default for this OS
    models_dir: str = ""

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
    #: files a turn produced, for the phone to list and fetch; empty means beside the logs
    files_dir: str = ""

    #: the second browser's own profile (never the person's main one); empty means the default
    browser_profile_dir: str = ""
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
    khamsat_user_agent: str = "PeacockMythos/1.0 (+https://github.com/nano-muse/nanoMuse)"

    # the two models under the one name, and the memory plan that keeps them apart
    code: CodeModel = Field(default_factory=CodeModel)
    router: RouterConfig = Field(default_factory=RouterConfig)
    #: one at a time: 16 GB cannot hold both at a working context, and swapping on
    #: demand is slower but never thrashes. Set false on a machine with the memory.
    one_model_at_a_time: bool = True
    ram_budget_gb: float = 16.0
    #: how long a model may take to answer its health endpoint before a swap gives up
    load_timeout: float = 180.0

    # how it comes back after a reboot
    autostart: Autostart = "service"
    service_name: str = "PeacockMythos"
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

    # ---------------------------------------------------------------- the two models

    def models_dir_path(self) -> Path:
        """Where pulled files land: the setting, or the per-OS default."""
        if self.models_dir:
            return Path(self.models_dir).expanduser()
        if os.name == "nt":
            return PROGRAM_DATA_DIR / "models"
        return Path.home() / ".peacock-mythos" / "models"

    def general_path(self) -> Path:
        if self.model_path:
            return Path(self.model_path).expanduser()
        return self.models_dir_path() / "gemma-4-12B-it-Q4_K_M.gguf"

    def code_path(self) -> Path:
        if self.code.model_path:
            return Path(self.code.model_path).expanduser()
        return self.models_dir_path() / self.code.source_file

    def model_specs(self) -> dict[str, ModelSpec]:
        """Both models as one shape, so list, pull and check never special-case."""
        general = ModelSpec(
            key="general",
            base_model=self.base_model,
            license=self.license,
            source_repo="ggml-org/gemma-4-12B-it-GGUF",
            source_file="gemma-4-12B-it-Q4_K_M.gguf",
            model_path=str(self.general_path()),
            size_bytes=0,
            port=self.port,
            ctx_size=self.ctx_size,
            kv_cache_type=self.kv_cache_type,
            parallel=self.parallel,
            extra_args=list(self.extra_server_args),
            resident_bytes=9_500_000_000,
            purpose="general",
        )
        code = ModelSpec(
            key="code",
            base_model=self.code.base_model,
            license=self.code.license,
            source_repo=self.code.source_repo,
            source_file=self.code.source_file,
            model_path=str(self.code_path()),
            size_bytes=self.code.size_bytes,
            sha256=self.code.sha256,
            port=self.code.port,
            ctx_size=self.code.ctx_size,
            kv_cache_type=self.code.kv_cache_type,
            extra_args=list(self.code.extra_args),
            resident_bytes=self.code.resident_bytes,
            purpose="code",
        )
        return {"general": general, "code": code}

    def spec(self, key: str) -> ModelSpec:
        specs = self.model_specs()
        if key not in specs:
            raise ValueError(f"unknown model {key!r}; the runtime has {sorted(specs)}")
        return specs[key]

    def base_url_for(self, key: str) -> str:
        if key == "general":
            return self.base_url
        return f"http://{self.host}:{self.code.port}"

    def health_url_for(self, key: str) -> str:
        return self.base_url_for(key).rstrip("/") + self.health_path

    def chat_url_for(self, key: str) -> str:
        return self.base_url_for(key).rstrip("/") + "/v1/chat/completions"

    def server_argv_for(self, key: str, executable: str = "llama-server") -> list[str]:
        """The command for one model. The general one keeps ``server_argv`` verbatim."""
        if key == "general":
            return self.server_argv(executable)
        spec = self.spec("code")
        argv = [
            executable,
            "--model",
            spec.model_path,
            "--host",
            self.host,
            "--port",
            str(spec.port),
            "--ctx-size",
            str(spec.ctx_size),
            "--cache-type-k",
            spec.kv_cache_type,
            "--cache-type-v",
            spec.kv_cache_type,
            "--parallel",
            str(spec.parallel),
            "--jinja",
        ]
        if self.api_key:
            argv += ["--api-key", self.api_key]
        argv += list(spec.extra_args)
        return argv

    def sampling_for(self, key: str) -> dict[str, float]:
        """The sampling the model's own card asks for."""
        if key == "code":
            return {
                "temperature": self.code.temperature,
                "top_p": self.code.top_p,
                "top_k": float(self.code.top_k),
            }
        return {
            "temperature": self.temperature,
            "top_p": self.top_p,
            "top_k": float(self.top_k),
        }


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
    "CodeModel",
    "ModelKey",
    "ModelSpec",
    "RouterConfig",
    "ToolRuntimeConfig",
    "default_path",
    "load_config",
    "save_config",
]
