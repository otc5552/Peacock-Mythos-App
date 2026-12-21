"""Repair: read a failure, make the smallest change that addresses its cause, verify, report.

A repair loop is not a magic fixer. It works only on failures whose cause it can read from the
text: a resource aapt2 rejected, a Kotlin diagnostic with a file and a line, a unit test that
named itself, a formatter that named the files it would rewrite. When it cannot read the cause it
stops and says what it saw - a clear report is a success, a guess shipped as a fix is not.
"""

from peacock_mythos.repair.loop import RepairLoop, RepairReport
from peacock_mythos.repair.signals import Failure, parse_failure

__all__ = ["RepairLoop", "RepairReport", "Failure", "parse_failure"]
