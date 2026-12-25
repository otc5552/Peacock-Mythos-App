"""Keeping the model server up: start it, watch it, bring it back.

On Windows the whole stack is one service. NSSM runs this module, this module runs
``llama-server`` as its child and polls the server's health endpoint, and a server
that dies or stops answering is restarted with a short delay. If this process dies,
NSSM restarts it (``AppExit Default Restart``), so a crash at either level ends with
the system back up and nothing for the person to touch.
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from threading import Event
from typing import Any

from peacock_mythos.logger import logger
from peacock_mythos.toolrt.config import ModelSpec, ToolRuntimeConfig


class Supervisor:
    """The parent process of the model server."""

    def __init__(
        self,
        config: ToolRuntimeConfig,
        *,
        executable: str = "llama-server",
        log_dir: Path | None = None,
    ):
        self.config = config
        self.executable = executable
        self.log_dir = log_dir or Path(config.log_dir).expanduser()
        self.process: subprocess.Popen[bytes] | None = None
        self.restarts = 0

    # ------------------------------------------------------------------ the child

    def start(self) -> subprocess.Popen[bytes] | None:
        """Start llama-server, or return None when there is no model to serve yet."""
        if not self.config.model_path:
            self._note("no model_path in the config: nothing to start")
            return None
        argv = self.config.server_argv(self.executable)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        out = (self.log_dir / "server.log").open("ab")
        self._note("starting " + " ".join(argv))
        self.process = subprocess.Popen(  # noqa: S603 - the argv comes from the config file
            argv, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL
        )
        return self.process

    def stop(self, timeout: float = 10.0) -> None:
        process = self.process
        if process is None or process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
        self._note("stopped the model server")

    # ------------------------------------------------------------------ health

    def healthy(self) -> bool:
        """The server's own health endpoint. Public, so no key is needed."""
        try:
            with urllib.request.urlopen(  # noqa: S310 - a local http:// URL from the config
                self.config.health_url(), timeout=self.config.health_timeout
            ) as response:
                if response.status != 200:
                    return False
                body = response.read().decode("utf-8", "replace")
        except (urllib.error.URLError, OSError):
            return False
        try:
            status = str(json.loads(body).get("status", "ok")).lower()
        except json.JSONDecodeError:
            return True
        return status in ("ok", "ready", "healthy", "no slot available")

    def wait_until_healthy(self, timeout: float = 120.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.healthy():
                return True
            time.sleep(min(2.0, max(0.2, self.config.health_interval / 2)))
        return False

    # ------------------------------------------------------------------ the loop

    def run_forever(self, stop: Event | None = None) -> None:
        """Serve until stopped: restart a dead child, and one that stopped answering."""
        stop = stop or Event()
        self.start()
        misses = 0
        self._note("supervisor up")
        while not stop.is_set():
            if self.process is not None and self.process.poll() is not None:
                self._note(f"the model server exited with {self.process.returncode}")
                self._restart()
                misses = 0
            elif self.process is not None and not self.healthy():
                misses += 1
                if misses >= 3:
                    self._note("the model server stopped answering: restarting it")
                    self.stop()
                    self._restart()
                    misses = 0
            else:
                misses = 0
            stop.wait(self.config.health_interval)
        self.stop()
        self._note("supervisor stopped")

    def _restart(self) -> None:
        if self.restarts >= self.config.max_restarts:
            self._note(
                f"gave up after {self.restarts} restarts; the server's own log has the reason"
            )
            return
        self.restarts += 1
        time.sleep(self.config.restart_delay)
        self.start()

    def _note(self, message: str) -> None:
        line = f"{datetime.now().astimezone().isoformat(timespec='seconds')} {message}"
        logger.info("[toolrt] {}", message)
        try:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            with (self.log_dir / "supervisor.log").open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            pass


class ModelServer:
    """One ``llama-server`` child for one model, with its own port and its own log."""

    def __init__(
        self,
        config: ToolRuntimeConfig,
        key: str,
        *,
        executable: str = "llama-server",
        log_dir: Path | None = None,
        popen: Callable[..., subprocess.Popen[bytes]] = subprocess.Popen,
    ):
        self.config = config
        self.key = key
        self.spec: ModelSpec = config.spec(key)
        self.executable = executable
        self.log_dir = log_dir or Path(config.log_dir).expanduser()
        self.process: subprocess.Popen[bytes] | None = None
        self._popen = popen

    # ------------------------------------------------------------------ the child

    @property
    def base_url(self) -> str:
        return self.config.base_url_for(self.key)

    @property
    def log_path(self) -> Path:
        return self.log_dir / f"server-{self.key}.log"

    def start(self) -> None:
        argv = self.config.server_argv_for(self.key, self.executable)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        out = self.log_path.open("ab")
        self._note("starting " + " ".join(argv))
        self.process = self._popen(  # noqa: S603 - the argv comes from the config file
            argv, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL
        )

    def alive(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def stop(self, timeout: float = 15.0) -> None:
        process = self.process
        if process is None or process.poll() is not None:
            self.process = None
            return
        process.terminate()
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        self.process = None
        self._note("stopped")

    # ------------------------------------------------------------------ health

    def healthy(self) -> bool:
        try:
            with urllib.request.urlopen(  # noqa: S310 - a local http:// URL from the config
                self.config.health_url_for(self.key), timeout=self.config.health_timeout
            ) as response:
                if response.status != 200:
                    return False
                body = response.read().decode("utf-8", "replace")
        except (urllib.error.URLError, OSError):
            return False
        try:
            status = str(json.loads(body).get("status", "ok")).lower()
        except json.JSONDecodeError:
            return True
        return status in ("ok", "ready", "healthy", "no slot available")

    def wait_until_healthy(self, timeout: float | None = None) -> bool:
        deadline = time.monotonic() + (timeout if timeout is not None else self.config.load_timeout)
        while time.monotonic() < deadline:
            if not self.alive():
                return False
            if self.healthy():
                return True
            time.sleep(min(2.0, max(0.2, self.config.health_interval / 2)))
        return False

    def tail(self, lines: int = 6) -> str:
        """The last few lines of this model's own log, for an error a person can read."""
        try:
            text = self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return ""
        return " / ".join(line.strip() for line in text[-lines:] if line.strip())

    def _note(self, message: str) -> None:
        line = f"{datetime.now().astimezone().isoformat(timespec='seconds')} [{self.key}] {message}"
        logger.info("[toolrt] {}: {}", self.key, message)
        try:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            with (self.log_dir / "supervisor.log").open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            pass


class ModelHost:
    """Which model is loaded right now, and the memory plan that keeps it to one.

    A 16 GB laptop cannot hold both models at a working context: the general one is
    about 7.5 GB resident and the coding one about 8.1 GB, before either KV cache. So
    one is loaded at a time, the one the next turn needs. A turn that needs the other
    one waits for the swap instead of racing it, and nothing is started at boot, so a
    machine that is not being used is not holding a model.

    ``one_model_at_a_time = false`` keeps both up on a machine with the memory. It is
    still ignored when the config's own numbers say the two do not fit in
    ``ram_budget_gb``: the flag is a wish, the budget is the machine.
    """

    def __init__(
        self,
        config: ToolRuntimeConfig,
        *,
        executable: str = "llama-server",
        log_dir: Path | None = None,
        popen: Callable[..., subprocess.Popen[bytes]] = subprocess.Popen,
    ):
        self.config = config
        self.executable = executable
        self.log_dir = log_dir or Path(config.log_dir).expanduser()
        self._popen = popen
        self._servers: dict[str, ModelServer] = {}
        self._resident: str | None = None
        self._lock = threading.RLock()
        self._restarts: dict[str, int] = {}

    # ------------------------------------------------------------------ the plan

    def budget_allows_both(self) -> bool:
        needed = sum(spec.resident_bytes for spec in self.config.model_specs().values())
        return needed <= int(self.config.ram_budget_gb * 1_000_000_000)

    def exclusive(self) -> bool:
        """One at a time: because it was asked for, or because the two do not fit."""
        return self.config.one_model_at_a_time or not self.budget_allows_both()

    @property
    def resident(self) -> str | None:
        return self._resident

    def server(self, key: str) -> ModelServer:
        server = self._servers.get(key)
        if server is None:
            server = ModelServer(
                self.config,
                key,
                executable=self.executable,
                log_dir=self.log_dir,
                popen=self._popen,
            )
            self._servers[key] = server
        return server

    # ------------------------------------------------------------------ the swap

    def ensure(self, key: str) -> ModelServer:
        """Make ``key`` the loaded model, stopping the other one first when it must."""
        with self._lock:
            spec = self.config.spec(key)
            if not Path(spec.model_path).expanduser().is_file():
                raise RuntimeError(
                    f"{spec.model_path} is not on this machine yet: "
                    f"run `python -m peacock_mythos.toolrt models pull {key}`"
                )
            server = self.server(key)
            if server.alive() and server.healthy():
                self._resident = key
                return server
            if server.alive():
                server.stop()
            if self.exclusive():
                for other_key, other in list(self._servers.items()):
                    if other_key == key or not other.alive():
                        continue
                    other._note("unloading to make room for " + key)
                    other.stop()
                    if self._resident == other_key:
                        self._resident = None
            server.start()
            if not server.wait_until_healthy():
                detail = server.tail()
                server.stop()
                raise RuntimeError(
                    f"the {key} model did not answer {self.config.health_url_for(key)} "
                    f"within {self.config.load_timeout:.0f}s" + (f": {detail}" if detail else "")
                )
            self._resident = key
            self._restarts[key] = 0
            return server

    def stop_all(self) -> None:
        with self._lock:
            for server in self._servers.values():
                server.stop()
            self._resident = None

    # ------------------------------------------------------------------ the loop

    def keep_alive(self, stop: Event | None = None) -> None:
        """Hold the service open: bring the resident model back if it dies.

        Nothing is loaded here. The first turn loads what it needs, which is what
        keeps an idle laptop from holding 8 GB for a conversation that may never come.
        """
        stop = stop or Event()
        while not stop.is_set():
            with self._lock:
                key = self._resident
                server = self._servers.get(key) if key else None
                if server is not None and not server.alive():
                    restarts = self._restarts.get(key or "", 0)
                    if restarts < self.config.max_restarts:
                        self._restarts[key or ""] = restarts + 1
                        server._note("the model server exited: starting it again")
                        time.sleep(self.config.restart_delay)
                        server.start()
                        server.wait_until_healthy()
                    else:
                        server._note(
                            f"gave up after {restarts} restarts; its own log has the reason"
                        )
                        self._resident = None
            stop.wait(self.config.health_interval)


def service_commands(config: ToolRuntimeConfig, python: str = "python") -> list[list[str]]:
    """The nssm commands that install the service, so a doc and a script cannot drift.

    ``AppExit Default Restart`` is what makes a crash come back on its own; the delay
    keeps a broken model from spinning the CPU while the person is not looking.
    """
    name = config.service_name
    return [
        ["nssm", "install", name, python, "-m", "peacock_mythos.toolrt", "serve"],
        ["nssm", "set", name, "Start", "SERVICE_AUTO_START"],
        ["nssm", "set", name, "AppExit", "Default", "Restart"],
        ["nssm", "set", name, "AppRestartDelay", str(int(config.restart_delay * 1000))],
        ["nssm", "set", name, "AppStdout", str(Path(config.log_dir) / "service.log")],
        ["nssm", "set", name, "AppStderr", str(Path(config.log_dir) / "service.log")],
        ["nssm", "start", name],
    ]


def fallback_task_command(config: ToolRuntimeConfig, python: str = "python") -> list[str]:
    """The documented fallback: the same command at logon, in the person's session.

    A service runs in session 0, where a CUDA device is normally reachable but not
    guaranteed on a laptop with two GPUs. If the card is not there, this runs the same
    supervisor inside the logged-in session instead.
    """
    return [
        "schtasks",
        "/Create",
        "/TN",
        config.service_name,
        "/SC",
        "ONLOGON",
        "/RL",
        "HIGHEST",
        "/TR",
        f'"{python}" -m peacock_mythos.toolrt serve',
        "/F",
    ]


def describe(config: ToolRuntimeConfig, path: Path | None = None) -> dict[str, Any]:
    """What the About screen and the check command read: one place for the attribution.

    ``models`` is the diagnostic view. The conversation never shows it: a person sees
    ``model_name`` and nothing else, and which of the two answered is a debug line.
    """
    return {
        "model_name": config.model_name,
        "base_model": config.base_model,
        "license": config.license,
        "server": config.base_url,
        "runtime": f"http://{config.runtime_host}:{config.runtime_port}",
        "config": str(path) if path else str(Path(config.log_dir).expanduser()),
        "autostart": config.autostart,
        "service": config.service_name,
        "models": [
            {
                "key": spec.key,
                "purpose": spec.purpose,
                "base_model": spec.base_model,
                "license": spec.license,
                "port": spec.port,
                "path": spec.model_path,
            }
            for spec in config.model_specs().values()
        ],
        "router": {
            "enabled": config.router.enabled,
            "force": config.router.force,
            "one_model_at_a_time": config.one_model_at_a_time,
            "ram_budget_gb": config.ram_budget_gb,
        },
    }


__all__ = [
    "ModelHost",
    "ModelServer",
    "Supervisor",
    "describe",
    "fallback_task_command",
    "service_commands",
]
