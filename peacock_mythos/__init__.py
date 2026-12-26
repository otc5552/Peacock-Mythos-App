"""Peacock Mythos: an open-source personal AI agent inspired by Meta's Muse.

One agent that does the work — search, browse, files, code, mail, MCP servers and
command-line tools, long-running goals, and, when you turn it on, the apps on your phone
through their screens; a separate Sentinel decides what may run and what leaves the
machine; a credential vault keeps secrets out of the model's sight; every action lands in
an audit log. ``peacock-mythos serve`` adds the app. Any OpenAI-compatible model.
"""

from __future__ import annotations

import os

__version__ = "1.0.11"
__all__ = ["__version__"]

# The product used to be called peacockMythos and read PEACOCK_* variables. An install that
# still exports them keeps working: anything the old name set is copied onto the new name
# once, at import, before any module reads the environment.
_LEGACY = "PEACOCK_"
for _old, _val in list(os.environ.items()):
    if _old.startswith(_LEGACY):
        os.environ.setdefault("PEACOCK_MYTHOS_" + _old[len(_LEGACY) :], _val)
del _old, _val
