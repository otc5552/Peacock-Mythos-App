"""This computer as a device: its screen as a picture, and — when Hands is on — as a hand.

:mod:`peacock_mythos.computer.screen` takes the picture (``mss`` and Pillow, or the platform's own
tool) and names the active window; :mod:`peacock_mythos.computer.hands` moves the mouse and types
(``pyautogui``, or ``xdotool`` on X11); :mod:`peacock_mythos.computer.link` is the object the
operator loop and the ``computer_*`` tools talk to, shaped like the phone's
:class:`~peacock_mythos.phone.link.PhoneLink` so one loop serves both.
"""

from peacock_mythos.computer.screen import active_window, capture, take_screenshot

__all__ = ["active_window", "capture", "take_screenshot"]
