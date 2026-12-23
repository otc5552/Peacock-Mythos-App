"""``python -m peacock_mythos.toolrt``: serve the model, or check that it all works.

``serve`` is what the Windows service runs. ``check`` is the short command a person can
run on their own laptop: it reads the config, proves it round-trips, asks the server how
it feels, and (when the model is there) makes one constrained call so the whole path is
exercised, not described.

``models`` is the one command anyone needs for the two model files: ``list`` says what is
on the disk and what is missing, ``pull`` downloads the missing one with a resume and a
progress line, and ``check`` asks a loaded model how it feels. A person should never run
a download by hand.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path

from peacock_mythos.toolrt.client import LlamaServerClient
from peacock_mythos.toolrt.config import (
    ToolRuntimeConfig,
    default_path,
    load_config,
    save_config,
)
from peacock_mythos.toolrt.loop import ToolRuntime
from peacock_mythos.toolrt.models import ModelStore, PullError, human_bytes
from peacock_mythos.toolrt.registry import ToolRegistry, ToolSpec
from peacock_mythos.toolrt.router import decide
from peacock_mythos.toolrt.supervisor import describe


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m peacock_mythos.toolrt",
        description="The tool runtime around the local model.",
    )
    parser.add_argument("--config", help="path to toolrt.json (default: the standard one)")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("serve", help="run the model server and keep it up")
    sub.add_parser("show", help="print the effective config and where it lives")

    write = sub.add_parser("init", help="write the config file with the defaults")
    write.add_argument("--force", action="store_true", help="overwrite an existing file")

    browser = sub.add_parser("browser", help="the second browser on this laptop")
    browser.add_argument(
        "action",
        choices=["status", "start", "stop", "sign-in"],
        help="what to do with it",
    )

    check = sub.add_parser("check", help="check the config, the server and one call")
    check.add_argument(
        "--offline", action="store_true", help="skip the parts that need the model server"
    )

    models = sub.add_parser("models", help="the two model files: list, pull, check")
    models.add_argument("action", choices=["list", "pull", "check"], help="what to do with them")
    models.add_argument("key", nargs="?", help="general or code (default: both)")
    models.add_argument("--verify", action="store_true", help="pull: hash the file after it lands")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    path = Path(args.config).expanduser() if args.config else default_path()
    config = load_config(path)

    if args.command == "show":
        print(json.dumps({**describe(config, path), **config.model_dump(mode="json")}, indent=2))
        return 0

    if args.command == "init":
        if path.exists() and not args.force:
            print(f"{path} already exists; pass --force to overwrite it", file=sys.stderr)
            return 1
        written = save_config(config, path)
        print(f"wrote {written}")
        return 0

    if args.command == "browser":
        return _browser(config, args.action)

    if args.command == "serve":
        return _serve(config)

    if args.command == "models":
        return _models(config, args.action, args.key, verify=args.verify)

    return _check(config, path, offline=args.offline)


def _serve(config: ToolRuntimeConfig) -> int:
    """The service: the two models under one host, and the same-WiFi endpoint.

    Nothing is loaded at boot. The first turn loads the model it needs, so a laptop
    that is on but not being asked anything is not holding eight gigabytes.
    """
    import threading

    from peacock_mythos.toolrt import lan, service

    stop = threading.Event()
    if config.lan_enabled:
        token = config.lan_token or config.runtime_token
        if token:
            server = lan.LanServer(service.handler(config), token, port=config.lan_port)
            port = server.start()
            beacon = lan.LanBeacon(
                lan.LanPeer(name=config.lan_name or config.model_name, host="0.0.0.0", port=port),
                port=config.lan_discovery_port,
            )
            beacon.start()
            print(f"the LAN endpoint is on port {port}")
        else:
            print(
                "lan_token and runtime_token are empty, so the LAN endpoint stays off: "
                "an open port on a shared WiFi is not a fallback"
            )
    _start_http(config)
    host = service.host_for(config)
    try:
        host.keep_alive(stop)
    finally:
        stop.set()
        host.stop_all()
    return 0


def _start_http(config: ToolRuntimeConfig) -> None:
    """Serve the OpenAI-compatible endpoint on the runtime port, in this process.

    This is the one address the phone is pointed at: it looks like a chat API, and the
    router, the model swap and the tool loop all happen behind it.
    """
    import threading

    import uvicorn

    from peacock_mythos.toolrt.server import create_app

    app = create_app(config)
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host=config.runtime_host,
            port=config.runtime_port,
            log_level="warning",
            access_log=False,
        )
    )
    thread = threading.Thread(target=server.run, name="toolrt-http", daemon=True)
    thread.start()
    print(f"the runtime is on http://{config.runtime_host}:{config.runtime_port}/v1")


def _progress_printer(name: str) -> Callable[[int, int], None]:
    """A download line about once a second, so a slow link still looks alive."""
    at = [0.0]

    def report(done: int, total: int) -> None:
        now = time.monotonic()
        if now - at[0] < 1.0 and done != total:
            return
        at[0] = now
        if total:
            share = 100.0 * done / total
            print(
                f"  {name}: {human_bytes(done)} of {human_bytes(total)} ({share:.1f}%)",
                flush=True,
            )
        else:
            print(f"  {name}: {human_bytes(done)}", flush=True)

    return report


def _models(
    config: ToolRuntimeConfig, action: str, key: str | None, *, verify: bool = False
) -> int:
    """list, pull, or check the two model files. Never a hand-run download."""
    store = ModelStore(config)
    keys = [key] if key else list(store.specs())

    if action == "list":
        for status in store.statuses():
            state = "ready" if status.present else "missing"
            size = human_bytes(status.bytes_on_disk) if status.present else "-"
            print(
                f"{status.key:8} {state:8} {size:>10}  port {status.port}  "
                f"{status.base_model} ({status.license})"
            )
            print(f"{'':8} {status.path}")
            if not status.present:
                print(f"{'':8} pull it with: models pull {status.key}")
        return 0

    if action == "pull":
        for name in keys:
            status = store.status(name)
            if status.present and store.verify(name)[0]:
                print(f"{name}: already there at {status.path}")
                continue
            print(f"{name}: pulling {status.source} ({human_bytes(status.expected_bytes)})")
            try:
                path = store.pull(name, progress=_progress_printer(name))
            except (PullError, OSError) as e:
                print(f"{name}: {e}", file=sys.stderr)
                return 1
            print(f"{name}: wrote {path}")
            if verify:
                ok, detail = store.verify(name)
                print(f"{name}: {'verified' if ok else 'NOT verified'}: {detail}")
                if not ok:
                    return 1
        return 0

    # check: is the file right, and is that model answering on its port?
    problems: list[str] = []
    for name in keys:
        status = store.status(name)
        ok, detail = store.verify(name)
        print(f"{name}: {detail}")
        if not ok:
            problems.append(f"{name}: {detail}")
            continue
        client = LlamaServerClient(config, model_key=name)
        healthy = asyncio.run(client.health())
        asyncio.run(client.aclose())
        print(f"{name}: health {config.health_url_for(name)}: {'ok' if healthy else 'no answer'}")
        if not healthy:
            problems.append(f"{name}: not answering on port {status.port}")
    return _report(problems)
def _browser(config: ToolRuntimeConfig, action: str) -> int:
    """The second browser: is it up, open it, close it, or open it for him to sign in.

    This is the kill switch as much as the launcher: a browser holding his sessions has
    to be something he can see and stop from one command.
    """
    from peacock_mythos.toolrt.laptop_browser import LaptopBrowser, ProfileRefused

    browser = LaptopBrowser(config)

    if action == "status":
        state = browser.status()
        if state.running:
            print(f"running on {state.profile} (pid {state.pid}, since {state.started_at})")
        else:
            print(f"not running. Its profile is {state.profile}, and it is not your own.")
        return 0

    if action == "stop":
        print("stopped" if browser.stop() else "it was not running")
        return 0

    headless = action != "sign-in"
    try:
        state = browser.start(headless=headless)
    except (ProfileRefused, RuntimeError) as e:
        print(str(e), file=sys.stderr)
        return 1
    print(f"the second browser is open on {state.profile} (pid {state.pid})")
    if not headless:
        print("Sign in to what you want there, by hand. Nothing of yours passes through")
        print("the runtime. When you are done, run: browser stop")
    return 0


def _check(config: ToolRuntimeConfig, path: Path, *, offline: bool) -> int:
    """Every piece the design claims, exercised rather than asserted."""
    problems: list[str] = []
    print(f"config: {path} ({'found' if path.exists() else 'not there, using defaults'})")

    # 1. the config round-trips: what a reboot reads is what was written
    probe = Path(config.log_dir).expanduser() / "_config_roundtrip.json"
    try:
        save_config(config, probe)
        again = load_config(probe)
        if again != config:
            problems.append("the config did not survive a save and a reload")
        else:
            print("config round-trip: ok")
    except OSError as e:
        problems.append(f"could not write the config: {e}")
    finally:
        probe.unlink(missing_ok=True)

    # 2. the attribution the licence asks for is in the file, not in a comment
    if not config.base_model or not config.license:
        problems.append("base_model and license must name the real model and its licence")
    else:
        print(f"attribution: {config.model_name} runs {config.base_model} ({config.license})")
        for spec in config.model_specs().values():
            print(f"  {spec.key}: {spec.base_model} ({spec.license}) on port {spec.port}")
    print(
        f"router: {decide(config, 'hello')} for a greeting, "
        f"{decide(config, 'fix this traceback in main.py')} for a coding request"
    )

    # 3. the command the supervisor would run
    argv = config.server_argv()
    print("server command: " + " ".join(argv))
    if not config.model_path:
        problems.append(
            "model_path is empty: the host has nothing to start. Run "
            "`models pull` to fetch both files, or set model_path in the config"
        )
    elif not Path(config.model_path).expanduser().exists():
        print(f"note: {config.model_path} is not on this machine yet")

    if offline:
        return _report(problems)

    # 4. is the server there, and does it take a schema?
    client = LlamaServerClient(config)
    healthy = asyncio.run(client.health())
    print(f"health {config.health_url()}: {'ok' if healthy else 'no answer'}")
    if not healthy:
        problems.append(
            "the model server is not answering: start it, or run the service, then try again"
        )
        return _report(problems)

    return _report(problems + asyncio.run(_live_call(config, client)))


async def _live_call(config: ToolRuntimeConfig, client: LlamaServerClient) -> list[str]:
    """One real constrained call: the shape, the validation and the log, end to end."""
    registry = ToolRegistry(
        [
            ToolSpec(
                name="echo",
                description="Repeat the text back. The self-check's only tool.",
                parameters={
                    "type": "object",
                    "properties": {"text": {"type": "string", "minLength": 1}},
                    "required": ["text"],
                    "additionalProperties": False,
                },
                examples=[{"text": "hello"}],
            )
        ]
    )
    runtime = ToolRuntime(config, client, session_id="self-check")
    messages = [{"role": "user", "content": "Say hello with the echo tool."}]
    try:
        step = await runtime.next_call(messages, registry)
    except Exception as e:  # the check reports, it does not crash
        return [f"the constrained call failed: {type(e).__name__}: {e}"]
    finally:
        await client.aclose()
    if step is None:
        return [
            "the model answered without calling a tool; that is allowed, "
            "but it does not prove the constraint. Try: check again"
        ]
    print(f"constrained call: {step.envelope()} ({step.attempts} attempt(s))")
    log = Path(config.log_dir).expanduser() / f"{date.today()}.jsonl"
    print(f"trace: {log}")
    return []


def _report(problems: list[str]) -> int:
    if not problems:
        print("check passed")
        return 0
    print("")
    for problem in problems:
        print(f"- {problem}")
    return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
