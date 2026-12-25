"""Booking and the money stop: nothing is charged, and nothing is claimed as booked."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from peacock_mythos.toolrt.config import ToolRuntimeConfig
from peacock_mythos.toolrt.payments import (
    Purchase,
    StopReason,
    method_labels,
    stop,
)
from peacock_mythos.toolrt.permissions import DANGER, Decision, PermissionModel
from peacock_mythos.toolrt.tools import build_registry
from peacock_mythos.toolrt.tools.base import ToolContext


def context(tmp_path: Path, **kwargs) -> ToolContext:
    config = ToolRuntimeConfig(log_dir=str(tmp_path / "logs"), **kwargs)
    return ToolContext(config=config)


def run(registry, name: str, arguments: dict) -> str:
    outcome = asyncio.run(registry.execute(name, arguments))
    assert outcome.ok, outcome.error
    return outcome.output


# ------------------------------------------------------------------ the money rule


def test_with_no_working_card_the_purchase_stops_and_says_so():
    result = stop(Purchase(merchant="مطعم", item="عشاء لشخصين", total="450", currency="EGP"))
    assert result.reason is StopReason.no_method
    assert result.paid is False
    assert "was not paid" in result.message
    assert "nothing was booked" in result.message
    assert "do not say it is booked" in result.message.lower()


def test_a_saved_card_is_not_permission():
    result = stop(
        Purchase(merchant="مطعم", item="عشاء", total="450", url="https://example.com/pay"),
        methods=("card ending 4321",),
    )
    assert result.reason is StopReason.needs_approval
    assert result.paid is False
    assert "his yes for this exact amount" in result.message
    assert "a saved card is not permission" in result.message
    assert "https://example.com/pay" in result.message


def test_even_with_his_yes_the_runtime_does_not_charge():
    result = stop(
        Purchase(merchant="مطعم", item="عشاء", total="450"),
        methods=("card ending 4321",),
        approved=True,
    )
    assert result.reason is StopReason.handover
    assert result.paid is False
    assert "his to finish" in result.message
    assert "Do not report the booking as paid" in result.message


def test_a_purchase_needs_the_checkouts_own_total_and_what_it_buys():
    with pytest.raises(ValueError, match="total is required"):
        Purchase(merchant="مطعم", item="عشاء", total="  ")
    with pytest.raises(ValueError, match="item is required"):
        Purchase(merchant="مطعم", item="", total="450")


def test_a_card_number_in_the_config_never_reaches_the_sentence():
    labels = method_labels(["card ending 4321", " 4111 1111 1111 1111 ", ""])
    assert labels == ("card ending 4321", "a saved card")


# ------------------------------------------------------------------------ the tools


def test_booking_pay_never_charges_and_names_the_page(tmp_path: Path):
    registry = build_registry(context(tmp_path).config, context=context(tmp_path))
    output = run(
        registry,
        "booking_pay",
        {
            "merchant": "مطعم",
            "item": "عشاء لشخصين",
            "total": "450",
            "currency": "EGP",
            "url": "https://example.com/checkout",
        },
    )
    assert "was not paid" in output
    assert "https://example.com/checkout" in output
    assert "paid" in output.lower()


def test_a_configured_card_still_asks_before_it_spends(tmp_path: Path):
    ctx = context(tmp_path, payment_methods=["card ending 4321"])
    registry = build_registry(ctx.config, context=ctx)
    output = run(registry, "booking_pay", {"merchant": "مطعم", "item": "عشاء", "total": "450"})
    assert "his yes for this exact amount" in output


def test_booking_hold_prepares_the_request_and_does_not_claim_it(tmp_path: Path):
    ctx = context(tmp_path)
    registry = build_registry(ctx.config, context=ctx)
    output = run(
        registry,
        "booking_hold",
        {
            "venue": "مطعم",
            "when": "2026-12-24 20:00",
            "party": 2,
            "name": "مصطفى",
            "url": "https://example.com/booking",
        },
    )
    assert "hold not placed" in output
    assert "2 at مطعم" in output
    assert "Do not say it is booked" in output


def test_a_hold_that_commits_him_to_money_stops_at_payment(tmp_path: Path):
    ctx = context(tmp_path)
    registry = build_registry(ctx.config, context=ctx)
    output = run(
        registry,
        "booking_hold",
        {
            "venue": "مطعم",
            "when": "2026-12-24 20:00",
            "party": 2,
            "name": "مصطفى",
            "price": "450 EGP",
            "commits_to_payment": True,
        },
    )
    assert "was not paid" in output


def test_a_committing_hold_without_a_price_is_refused(tmp_path: Path):
    ctx = context(tmp_path)
    registry = build_registry(ctx.config, context=ctx)
    outcome = asyncio.run(
        registry.execute(
            "booking_hold",
            {
                "venue": "مطعم",
                "when": "2026-12-24 20:00",
                "party": 2,
                "name": "مصطفى",
                "commits_to_payment": True,
            },
        )
    )
    assert not outcome.ok
    assert "price is required" in outcome.error


def test_a_hold_without_a_party_is_refused(tmp_path: Path):
    ctx = context(tmp_path)
    registry = build_registry(ctx.config, context=ctx)
    outcome = asyncio.run(
        registry.execute(
            "booking_hold",
            {"venue": "مطعم", "when": "2026-12-24 20:00", "party": 0, "name": "مصطفى"},
        )
    )
    assert not outcome.ok
    assert "party" in outcome.error


def test_both_booking_tools_ask_first_and_are_dangerous(tmp_path: Path):
    ctx = context(tmp_path)
    registry = build_registry(ctx.config, context=ctx)
    assert "booking_hold" in registry
    assert "booking_pay" in registry
    model = PermissionModel()
    for name in ("booking_hold", "booking_pay"):
        policy = model.policy(name)
        assert policy is not None
        assert policy.risk == DANGER
        assert model.decision(name) is Decision.approve


def test_the_config_starts_with_no_way_to_pay(tmp_path: Path):
    config = ToolRuntimeConfig(log_dir=str(tmp_path / "logs"))
    assert config.payment_methods == []
    assert config.payment_currency == "EGP"
