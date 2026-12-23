"""The tool runtime: one schema-constrained tool call at a time, around a local model.

The app's agent loop already decides what to do and the Sentinel already decides what
may run. What a small local model is bad at is the *shape* of a tool call: picking the
right tool out of a long catalogue and filling its arguments without drifting. This
package puts a narrow layer between the app and the model that asks for one call at a
time, constrains it with a JSON schema, checks it, and retries with the real error
instead of hoping the model notices.

``peacock_mythos.toolrt`` holds no state of its own: every setting is in one JSON file
(:mod:`peacock_mythos.toolrt.config`), so a reboot brings the same system back.
"""

from __future__ import annotations

from peacock_mythos.toolrt.config import ToolRuntimeConfig, load_config, save_config
from peacock_mythos.toolrt.loop import RuntimeTurn, Step, ToolRuntime
from peacock_mythos.toolrt.registry import ToolRegistry, ToolSpec

__all__ = [
    "RuntimeTurn",
    "Step",
    "ToolRegistry",
    "ToolRuntime",
    "ToolRuntimeConfig",
    "ToolSpec",
    "load_config",
    "save_config",
]
