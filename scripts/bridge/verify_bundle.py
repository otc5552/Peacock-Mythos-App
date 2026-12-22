"""Prove the packaged runtime is the bounded one, from the built exe rather than the commit.

The bridge installer bundles a PyInstaller one-file build of the runtime, and PyInstaller
compresses the modules inside it, so a plain string search of the exe proves nothing. This opens
the archive, pulls out the settings tool's code object, and reads its string constants.

Exit 0 only when the bounded behaviour is inside: the refusal for an endpoint the user never
approved, and the refusal that keeps pull requests the user's decision. Exit 1 if either is
missing, or if the old free-form endpoint whitelist is still there.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

MODULE = "peacock_mythos.tools.settings_tool"

MUST_CONTAIN = (
    "already approved",
    "opening a pull request on his repository is his decision, not a tool's",
)
MUST_NOT_CONTAIN = (
    # the old whitelist entry that let the agent repoint the endpoint anywhere
    "whether the repair loop may open a pull request",
)


def _strings(code, out: set[str]) -> None:
    """Every string constant in a code object, including nested functions."""
    for const in code.co_consts:
        if isinstance(const, str):
            out.add(const)
        elif hasattr(const, "co_consts"):
            _strings(const, out)


def load_module_code(exe: Path):
    from PyInstaller.archive.readers import CArchiveReader, ZlibArchiveReader

    archive = CArchiveReader(str(exe))
    pyz_bytes = archive.extract("PYZ-00.pyz")
    if pyz_bytes is None:
        raise SystemExit("no PYZ-00.pyz in the archive")
    with tempfile.NamedTemporaryFile(suffix=".pyz", delete=False) as handle:
        handle.write(pyz_bytes)
        pyz_path = handle.name
    pyz = ZlibArchiveReader(pyz_path)
    entry = pyz.extract(MODULE)
    if entry is None:
        raise SystemExit(f"{MODULE} is not in the bundle")
    if isinstance(entry, tuple):  # (is_package, code)
        entry = entry[1]
    return entry


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: verify_bundle.py path/to/peacock-bridge.exe")
        return 2
    exe = Path(sys.argv[1])
    code = load_module_code(exe)
    found: set[str] = set()
    _strings(code, found)
    blob = "\n".join(found)

    ok = True
    for needle in MUST_CONTAIN:
        present = needle in blob
        print(f"{'ok  ' if present else 'MISS'} contains: {needle}")
        ok = ok and present
    for needle in MUST_NOT_CONTAIN:
        absent = needle not in blob
        print(f"{'ok  ' if absent else 'FAIL'} absent:   {needle}")
        ok = ok and absent
    print(
        f"bundle: {exe.name} ({exe.stat().st_size} bytes), module {MODULE}, {len(found)} strings read"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
