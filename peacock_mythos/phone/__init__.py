"""The phone as a device the agent can operate: screens in, actions out.

Meta's Muse leans on services with APIs. Most of what a person in China does on a phone
has no API — 12306, WeChat, Alipay, Meituan — so Peacock Mythos can also work those apps the way
the person would: look at the screen, tap, type, swipe. Two things provide that screen:

* the Android app, through an accessibility service (the real phone), and
* the MobileGym module (a simulated phone in a browser tab, for the showcase and tests).

Both speak the same small protocol over the server's WebSocket (:mod:`peacock_mythos.phone.link`).
The agent sees a :class:`~peacock_mythos.phone.screen.Screen` — a screenshot, which app, how big,
keyboard or not, and the accessibility tree when the device sends one (``Screen.nodes``: the
password-field check and the Sentinel's look at what a tap lands on use it); the screenshot
is what the loop runs on, since a real phone cannot be relied on to have a tree — and acts
by coordinates through the ``phone_*`` tools (:mod:`peacock_mythos.tools.phone`).
Multi-step work on the screen runs in :class:`~peacock_mythos.phone.operator.PhoneOperator`, a
loop with its own model speaking the Qwen-VL ``mobile_use`` dialect, with every action still
passing through the Sentinel and every run leaving a trace (:mod:`peacock_mythos.phone.trace`).
"""

from peacock_mythos.phone.link import Device, PhoneLink
from peacock_mythos.phone.screen import Screen

__all__ = ["Device", "PhoneLink", "Screen"]
