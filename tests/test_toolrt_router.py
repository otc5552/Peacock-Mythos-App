"""The router: one decision, deterministic, and it says why it made it."""

from __future__ import annotations

import pytest

from peacock_mythos.toolrt.config import RouterConfig, ToolRuntimeConfig
from peacock_mythos.toolrt.router import CODE, GENERAL, decide


def test_a_greeting_is_the_general_model():
    route = decide(ToolRuntimeConfig(), "صباح الخير، عامل إيه النهاردة؟")
    assert route.model == GENERAL
    assert route.rule == "no code signal"


def test_a_fenced_python_block_is_the_coding_model():
    route = decide(ToolRuntimeConfig(), "شوف الكود ده\n```python\ndef f():\n    return 1\n```")
    assert route.model == CODE
    assert "fenced python" in route.rule


def test_a_fenced_block_without_a_language_is_not_enough():
    route = decide(ToolRuntimeConfig(), "ده اقتباس\n```\nمجرد كلام\n```")
    assert route.model == GENERAL


def test_a_code_file_name_is_the_coding_model():
    route = decide(ToolRuntimeConfig(), "ليه main.py بيرمي error؟")
    assert route.model == CODE
    assert route.rule == "a code file name (.py)"


def test_an_arabic_coding_word_is_the_coding_model():
    route = decide(ToolRuntimeConfig(), "صلح لي الدالة دي")
    assert route.model == CODE
    assert route.rule.startswith("a coding word")


def test_a_word_inside_a_longer_word_does_not_count():
    # "مصلحة" contains "صلح" and is not a request to fix code
    route = decide(ToolRuntimeConfig(), "رحت المصلحة النهاردة")
    assert route.model == GENERAL


def test_an_error_dump_is_the_coding_model():
    text = "Traceback (most recent call last):\nTypeError: unsupported operand"
    route = decide(ToolRuntimeConfig(), text)
    assert route.model == CODE
    assert route.rule.startswith("an error dump")


def test_the_config_can_force_one_model():
    config = ToolRuntimeConfig(router=RouterConfig(force=CODE))
    assert decide(config, "صباح الخير").model == CODE
    assert decide(config, "صباح الخير").rule == "forced to code"


def test_a_call_can_force_one_model_over_the_config():
    config = ToolRuntimeConfig(router=RouterConfig(force=CODE))
    route = decide(config, "صباح الخير", forced=GENERAL)
    assert route.model == GENERAL


def test_a_typo_in_force_fails_loudly():
    with pytest.raises(ValueError):
        decide(ToolRuntimeConfig(), "hello", forced="cdoe")


def test_the_router_can_be_switched_off():
    config = ToolRuntimeConfig(router=RouterConfig(enabled=False))
    route = decide(config, "fix main.py")
    assert route.model == GENERAL
    assert route.rule == "the router is off"


def test_the_same_request_always_routes_the_same_way():
    config = ToolRuntimeConfig()
    text = "اعمل لي endpoint جديد في app.ts"
    first = decide(config, text)
    assert all(decide(config, text) == first for _ in range(20))
