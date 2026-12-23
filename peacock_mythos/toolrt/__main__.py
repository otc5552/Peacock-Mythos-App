"""``python -m peacock_mythos.toolrt``: serve the model, or check that it all works.

``serve`` is what the Windows service runs. ``check`` is the short command a person can
run on their own laptop: it reads the config, proves it round-trips, asks the server how
it feels, and (when the model is there) makes one constrained call so the whole path is
exercised, not described.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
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
from peacock_mythos.toolrt.registry import ToolRegistry, ToolSpec
from peacock_mythos.toolrt.supervisor import Supervisor, describe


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

    check = sub.add_parser("check", help="check the config, the server and one call")
    check.add_argument(
        "--offline", action="store_true", help="skip the parts that need the model server"
    )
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

    if args.command == "serve":
        return _serve(config)

    return _check(config, path, offline=args.offline)


def _serve(config: ToolRuntimeConfig) -> int:
    """The service: the model server, its supervisor, and the same-WiFi endpoint."""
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
    try:
        Supervisor(config).run_forever(stop)
    finally:
        stop.set()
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

    # 3. the command the supervisor would run
    argv = config.server_argv()
    print("server command: " + " ".join(argv))
    if not config.model_path:
        problems.append("model_path is empty: the supervisor has nothing to start")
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
