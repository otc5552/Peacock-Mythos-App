"""Who may call the app's endpoints, and who may not.

The phone is on his Wi-Fi and the laptop is on his Wi-Fi. Accepting only
loopback and Tailscale made the app work on the desk and fail on any network
without Tailscale, which is the opposite of the point. Opening that door must
not widen what the laptop will fetch outward: that is a different rule in
_url_safety, and this file checks both directions stay separate.

Runs with plain python3:  python3 test_lan_access.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import peacock_bridge as pb  # noqa: E402


def check_loopback_and_lan_are_allowed():
    assert pb.allowed("127.0.0.1") is True
    assert pb.allowed("192.168.1.3") is True
    assert pb.allowed("10.0.0.5") is True
    assert pb.allowed("172.20.1.1") is True


def check_the_tailnet_is_still_allowed():
    assert pb.allowed("100.101.102.103") is True


def check_the_internet_is_not():
    assert pb.allowed("8.8.8.8") is False
    assert pb.allowed("172.32.1.1") is False, "172.32 is outside 172.16/12"
    assert pb.allowed("203.0.113.9") is False


def check_rubbish_is_refused():
    assert pb.allowed("") is False
    assert pb.allowed("not-an-ip") is False


def check_outward_fetch_is_a_separate_rule():
    """Opening the LAN must not open what the laptop fetches out."""
    ok, why = pb._url_safety("http://127.0.0.1:8080/health")
    assert ok is False, "an outward fetch of the bridge itself must still be refused: %s" % why
    ok2, _why2 = pb._url_safety("http://169.254.169.254/latest/meta-data/")
    assert ok2 is False, "cloud metadata must still be refused"


CHECKS = [check_loopback_and_lan_are_allowed, check_the_tailnet_is_still_allowed,
          check_the_internet_is_not, check_rubbish_is_refused,
          check_outward_fetch_is_a_separate_rule]


def main():
    failed = 0
    for check in CHECKS:
        try:
            check()
            print("PASS %s" % check.__name__)
        except Exception as exc:
            failed += 1
            print("FAIL %s: %s: %s" % (check.__name__, type(exc).__name__, exc))
    print("%d/%d passed" % (len(CHECKS) - failed, len(CHECKS)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
