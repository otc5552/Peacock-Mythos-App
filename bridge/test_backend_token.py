"""One token, two doors, and it rotates without a restart.

The tunnel makes a new token on every start and the backend must honour it at
once: a cached old value would refuse the phone that just pasted the new one.
These checks pin the rotation, the shared file, and the fail-closed behaviour.
"""
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import peacock_bridge as pb  # noqa: E402

CHECKS = 0


def ok(cond, what):
    global CHECKS
    assert cond, what
    CHECKS += 1


def with_tmp(fn):
    def wrapped():
        tmp = Path(tempfile.mkdtemp())
        old_file, old_cache = pb.BRIDGE_TOKEN_FILE, dict(pb._TOKEN_CACHE)
        pb.BRIDGE_TOKEN_FILE = tmp / "bridge-token"
        pb._TOKEN_CACHE.update(value=None, mtime=None)
        try:
            fn()
        finally:
            pb.BRIDGE_TOKEN_FILE = old_file
            pb._TOKEN_CACHE.clear()
            pb._TOKEN_CACHE.update(old_cache)
    return wrapped


@with_tmp
def check_created_once_and_reused():
    first = pb.bridge_token(create=True)
    ok(len(first) >= 24, "the token is too short")
    ok(pb.bridge_token() == first, "a second call changed the token")


@with_tmp
def check_rotation_is_seen_without_a_restart():
    first = pb.bridge_token(create=True)
    ok(pb.bridge_token() == first, "the cached value was not used")
    time.sleep(0.01)
    second = "rotated-token-value-that-is-long-enough-0123456789"
    pb.BRIDGE_TOKEN_FILE.write_text(second, encoding="utf-8")
    ok(pb.bridge_token() == second,
       "the backend kept the old token after the file changed")


@with_tmp
def check_missing_token_fails_closed():
    ok(pb.bridge_token(create=False) == "",
       "a missing token file returned a value instead of failing closed")


def check_request_token_reads_both_headers():
    ok(pb.request_token({"X-Peacock-Token": " abc "}) == "abc", "the header was not read")
    ok(pb.request_token({"Authorization": "Bearer xyz"}) == "xyz", "the bearer was not read")
    ok(pb.request_token({}) == "", "a request with no token returned one")


if __name__ == "__main__":
    failed = 0
    for check in (check_created_once_and_reused, check_rotation_is_seen_without_a_restart,
                  check_missing_token_fails_closed, check_request_token_reads_both_headers):
        try:
            check()
            print("PASS %s" % check.__name__)
        except Exception as exc:
            failed += 1
            print("FAIL %s: %s: %s" % (check.__name__, type(exc).__name__, exc))
    print("%d/%d passed" % (4 - failed, 4))
    sys.exit(1 if failed else 0)
