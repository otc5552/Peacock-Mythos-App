"""The entry point of the bundled runtime (PyInstaller): ``peacock-mythos`` with all its
subcommands, so the desktop app can run ``peacock-mythos serve`` without a Python install.
"""

from __future__ import annotations

import multiprocessing
import sys


def main() -> None:
    multiprocessing.freeze_support()
    # the bundle's OpenSSL knows the build machine's certificate paths, not this one's
    from peacock_mythos.certs import ensure_ca_bundle

    ensure_ca_bundle()
    # the bridge commands (console scripts in a pip install) are subcommands of this one
    # executable: `peacock-mythos device …`, `peacock-mythos browser …`, `peacock-mythos open …`
    if len(sys.argv) > 1 and sys.argv[1] in ("device", "browser", "open"):
        from peacock_mythos.bridge import cli as bridge

        which = sys.argv.pop(1)
        {"device": bridge.device_main, "browser": bridge.browser_main, "open": bridge.open_main}[
            which
        ]()
        return
    from peacock_mythos.cli import main as cli_main

    cli_main()


if __name__ == "__main__":
    main()
