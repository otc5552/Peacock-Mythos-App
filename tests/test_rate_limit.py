"""The public route has a budget per caller address.

The tunnel address is published so the phone can find it, which makes it
discoverable. These tests pin the behaviour that keeps a discoverable door
from becoming an open one.
"""

import importlib.util
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]


def load():
    spec = importlib.util.spec_from_file_location(
        "peacock_bridge_rl", ROOT / "bridge" / "peacock_bridge.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_budget_then_refusal():
    m = load()
    ok = []
    for _ in range(5):
        inside, _retry = m.rate_check("203.0.113.9", budget=5, window=60)
        ok.append(inside)
    assert ok == [True] * 5, ok
    inside, retry = m.rate_check("203.0.113.9", budget=5, window=60)
    assert inside is False
    assert 1 <= retry <= 61


def test_addresses_are_counted_separately():
    m = load()
    for _ in range(3):
        m.rate_check("198.51.100.1", budget=3, window=60)
    inside, _ = m.rate_check("198.51.100.1", budget=3, window=60)
    assert inside is False
    inside, _ = m.rate_check("198.51.100.2", budget=3, window=60)
    assert inside is True


def test_window_expires():
    m = load()
    inside, _ = m.rate_check("192.0.2.7", budget=1, window=0.2)
    assert inside is True
    inside, _ = m.rate_check("192.0.2.7", budget=1, window=0.2)
    assert inside is False
    import time

    time.sleep(0.3)
    inside, _ = m.rate_check("192.0.2.7", budget=1, window=0.2)
    assert inside is True


def test_refusal_counter_only_counts():
    m = load()
    before = m._RL_REFUSED["total"]
    m.rate_refused_note()
    m.rate_refused_note()
    assert m._RL_REFUSED["total"] == before + 2
    # The counter is a number, never a list of addresses.
    assert isinstance(m._RL_REFUSED["total"], int)


def test_table_does_not_grow_without_bound():
    m = load()
    for i in range(600):
        m.rate_check(f"10.0.{i // 250}.{i % 250}", budget=1, window=0.001)
    assert len(m._RL_HITS) <= 512


class _CoarseClock:
    """A timer that barely moves, as Windows has: every hit looks fresh.

    time.time() advances in ~15ms steps there, so a sweep that only drops entries older
    than the window drops nothing, and the table grew by one for every new address. The
    bound has to hold on the count alone, not on the clock.
    """

    @staticmethod
    def time():
        return 1_700_000_000.0


def test_the_bound_holds_even_when_no_entry_looks_stale():
    m = load()
    m._RL_HITS.clear()
    real = m.time
    m.time = _CoarseClock
    try:
        for i in range(2000):
            m.rate_check(f"10.1.{i // 250}.{i % 250}", budget=1, window=60)
    finally:
        m.time = real
    assert len(m._RL_HITS) <= 512
