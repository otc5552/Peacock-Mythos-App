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
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from threading import Event
from typing import Any

from peacock_mythos.logger import logger
from peacock_mythos.toolrt.config import ToolRuntimeConfig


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
    """What the About screen and the check command read: one place for the attribution."""
    return {
        "model_name": config.model_name,
        "base_model": config.base_model,
        "license": config.license,
        "server": config.base_url,
        "runtime": f"http://{config.runtime_host}:{config.runtime_port}",
        "config": str(path) if path else str(Path(config.log_dir).expanduser()),
        "autostart": config.autostart,
        "service": config.service_name,
    }


__all__ = ["Supervisor", "describe", "fallback_task_command", "service_commands"]
