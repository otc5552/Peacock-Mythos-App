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


def _collect(value, out: set[str]) -> None:
    """Strings, and strings inside the tuples the module keeps them in (FORBIDDEN is a tuple)."""
    if isinstance(value, str):
        out.add(value)
    elif isinstance(value, (tuple, list, set, frozenset)):
        for item in value:
            _collect(item, out)
    elif hasattr(value, "co_consts"):
        for const in value.co_consts:
            _collect(const, out)


def _strings(code, out: set[str]) -> None:
    """Every string constant in a code object, including nested functions and tuples."""
    _collect(code, out)


def load_module_code(exe: Path):
    from PyInstaller.archive.readers import CArchiveReader, ZlibArchiveReader

    archive = CArchiveReader(str(exe))
    # PyInstaller has moved this entry around between versions: find it rather than name it.
    names = [name for name in archive.toc if str(name).lower().endswith(".pyz")]
    if not names:
        listed = ", ".join(str(name) for name in list(archive.toc)[:10])
        raise SystemExit(f"no .pyz entry in the archive; it holds: {listed}")
    pyz_bytes = archive.extract(names[0])
    if pyz_bytes is None:
        raise SystemExit(f"{names[0]} could not be read from the archive")
    with tempfile.NamedTemporaryFile(suffix=".pyz", delete=False) as handle:
        handle.write(pyz_bytes)
        pyz_path = handle.name
    pyz = ZlibArchiveReader(pyz_path)
    keys = [str(key) for key in pyz.toc]
    matching = [key for key in keys if key == MODULE or key.endswith(MODULE)]
    if not matching:
        raise SystemExit(f"{MODULE} is not in the bundle; {len(keys)} modules present")
    entry = pyz.extract(matching[0])
    if entry is None:
        raise SystemExit(f"{matching[0]} could not be read from the bundle")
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
