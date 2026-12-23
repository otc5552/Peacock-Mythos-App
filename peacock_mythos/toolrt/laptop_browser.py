"""A second browser on the laptop: its own profile, driven by the runtime.

Facebook, WhatsApp Web and Instagram need a session that belongs to him. The honest way
to give the runtime one is a browser profile he signs into himself, once, by hand: no
password passes through the runtime, no cookie is imported, and the session is his own.

Two rules make that safe rather than reckless:

* **The profile is never his main one.** A dedicated folder holds this browser's profile,
  and :func:`check_profile` refuses to start if that folder is, or sits inside, the
  default profile of Edge, Chrome or Chromium on this machine. Driving the main profile
  would expose every account already signed in there.
* **He can stop it.** :meth:`LaptopBrowser.status` says whether it is running and which
  profile it holds, and :meth:`LaptopBrowser.stop` closes it, so a browser holding his
  sessions is never something he cannot see or switch off.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from peacock_mythos.logger import logger
from peacock_mythos.toolrt.config import ToolRuntimeConfig

STATE_NAME = "browser.json"


class ProfileRefused(Exception):
    """The profile asked for is the person's own browser profile, not a second one."""


def default_profile_roots() -> list[Path]:
    """The folders that belong to his own browsers on this machine.

    Everything here is off limits. The list is per platform because the paths are: on
    Windows both Edge and Chrome keep a ``User Data`` folder, on macOS it is
    ``Application Support``, and on Linux it is the XDG config folder.
    """
    home = Path.home()
    roots: list[Path] = []
    if os.name == "nt":
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
        roaming = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
        roots += [
            local / "Google" / "Chrome" / "User Data",
            local / "Microsoft" / "Edge" / "User Data",
            local / "Chromium" / "User Data",
            roaming / "Mozilla" / "Firefox" / "Profiles",
        ]
    elif sys.platform == "darwin":
        support = home / "Library" / "Application Support"
        roots += [
            support / "Google" / "Chrome",
            support / "Microsoft Edge",
            support / "Chromium",
            support / "Firefox" / "Profiles",
        ]
    else:
        config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
        roots += [
            config / "google-chrome",
            config / "chromium",
            config / "microsoft-edge",
            home / ".mozilla" / "firefox",
            home / "snap" / "chromium" / "common" / "chromium",
        ]
    return roots


def profile_dir(config: ToolRuntimeConfig) -> Path:
    """Where the second browser keeps its profile: never the person's own."""
    if config.browser_profile_dir:
        return Path(config.browser_profile_dir).expanduser()
    return Path(config.log_dir).expanduser().parent / "browser-profile"


def check_profile(path: Path) -> Path:
    """Refuse a profile that is, or sits inside, one of his own browsers' profiles."""
    resolved = path.expanduser().resolve()
    for root in default_profile_roots():
        try:
            root_resolved = root.expanduser().resolve()
        except OSError:  # a path that does not exist on this machine is not a risk
            continue
        if resolved == root_resolved or root_resolved in resolved.parents:
            raise ProfileRefused(
                f"{resolved} is your own browser's profile ({root_resolved}). The runtime "
                "drives a second browser with its own profile, never the one you are "
                "signed into everything with. Point browser_profile_dir somewhere else."
            )
    return resolved


@dataclass
class BrowserState:
    running: bool
    profile: str
    pid: int | None
    started_at: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "profile": self.profile,
            "pid": self.pid,
            "started_at": self.started_at,
        }


class LaptopBrowser:
    """The driven browser: start it on its own profile, ask what it is doing, stop it."""

    def __init__(self, config: ToolRuntimeConfig, *, launcher: Any = None):
        self.config = config
        self._launcher = launcher
        self._playwright: Any = None
        self._context: Any = None

    # ------------------------------------------------------------------ state

    @property
    def state_path(self) -> Path:
        return Path(self.config.log_dir).expanduser() / STATE_NAME

    def status(self) -> BrowserState:
        """What is running, from the state file, without starting anything."""
        path = self.state_path
        if not path.is_file():
            return BrowserState(False, str(profile_dir(self.config)), None, "")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return BrowserState(False, str(profile_dir(self.config)), None, "")
        pid = data.get("pid")
        alive = _alive(int(pid)) if isinstance(pid, int) else False
        return BrowserState(
            running=alive,
            profile=str(data.get("profile") or profile_dir(self.config)),
            pid=int(pid) if isinstance(pid, int) else None,
            started_at=str(data.get("started_at") or ""),
        )

    def _write_state(self, *, pid: int | None, profile: Path, started_at: str) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(
            json.dumps({"pid": pid, "profile": str(profile), "started_at": started_at}),
            encoding="utf-8",
        )

    # ------------------------------------------------------------------ running

    def start(self, *, headless: bool = False) -> BrowserState:
        """Open the second browser on its own profile and keep the session alive.

        Playwright is an optional extra: a machine without it is told so in one sentence
        instead of a stack trace.
        """
        profile = check_profile(profile_dir(self.config))
        profile.mkdir(parents=True, exist_ok=True)
        if self._launcher is None:
            try:
                from playwright.sync_api import sync_playwright
            except ImportError as e:  # pragma: no cover - the optional extra is missing
                raise RuntimeError(
                    "this machine has no Playwright, so the runtime cannot drive a browser: "
                    "install it with `pip install 'peacock-mythos[browser]'` and run "
                    "`playwright install chromium`"
                ) from e
            self._playwright = sync_playwright().start()
            self._context = self._playwright.chromium.launch_persistent_context(
                str(profile),
                headless=headless,
                args=["--no-first-run", "--no-default-browser-check"],
            )
        else:
            self._context = self._launcher(profile, headless)
        pid = _pid_of(self._context)
        started = _now()
        self._write_state(pid=pid, profile=profile, started_at=started)
        logger.info("[toolrt] the second browser is up on {}", profile)
        return BrowserState(True, str(profile), pid, started)

    def stop(self) -> bool:
        """Close the second browser. The profile and its sessions stay on disk."""
        stopped = False
        if self._context is not None:
            try:
                self._context.close()
            except Exception:  # a browser that already died is still stopped
                logger.debug("[toolrt] closing the second browser raised", exc_info=True)
            self._context = None
            stopped = True
        if self._playwright is not None:
            try:
                self._playwright.stop()
            except Exception:
                logger.debug("[toolrt] stopping Playwright raised", exc_info=True)
            self._playwright = None
        state = self.status()
        if state.pid is not None and _alive(state.pid):
            _terminate(state.pid)
            stopped = True
        self.state_path.unlink(missing_ok=True)
        return stopped


def _alive(pid: int) -> bool:
    """Is that process still there? No signal is sent; asking is enough."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _terminate(pid: int) -> None:
    try:
        os.kill(pid, 15)
    except OSError:
        logger.debug("[toolrt] could not stop the second browser's process {}", pid)


def _pid_of(context: Any) -> int | None:
    """The browser process behind a Playwright context, when it can be found."""
    for getter in ("browser",):
        browser = getattr(context, getter, None)
        if browser is None:
            continue
        process = getattr(browser, "process", None)
        pid = getattr(process, "pid", None)
        if isinstance(pid, int):
            return pid
    return None


def _now() -> str:
    from datetime import datetime

    return datetime.now().astimezone().isoformat(timespec="seconds")


__all__ = [
    "BrowserState",
    "LaptopBrowser",
    "ProfileRefused",
    "check_profile",
    "default_profile_roots",
    "profile_dir",
]
