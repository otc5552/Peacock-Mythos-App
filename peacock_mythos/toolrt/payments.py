"""Money: the one thing the runtime never does on its own.

Every tool that could spend goes through :func:`stop`, and the answer always has the
same shape: what the purchase was, why it did not go through, and where the page is.
The runtime holds no card, never charges one, never reports a purchase as paid, and
never assumes a payment went through because a form looked finished.

Three rules, from the brief, and they hold every single time:

* a purchase needs his yes for *that* purchase - an approval for one amount is not an
  approval for the next one;
* a saved card is never used without that yes either: "it is already on file" is not
  permission;
* with no working card the tool stops at the payment step and says so plainly, instead
  of pretending the booking went through.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class StopReason(str, Enum):
    """Why a purchase ended where it did."""

    no_method = "no_method"
    needs_approval = "needs_approval"
    handover = "handover"


@dataclass(frozen=True)
class Purchase:
    """What the checkout is about to commit, in the checkout's own words.

    ``total`` is the merchant's own final total, tax and fees included. The runtime
    never adds it up itself: a number it computed is a number the card will decline.
    """

    merchant: str
    item: str
    total: str
    currency: str = ""
    url: str = ""
    holds_card: bool = False

    def __post_init__(self) -> None:
        if not self.merchant.strip():
            raise ValueError("merchant is required")
        if not self.item.strip():
            raise ValueError("item is required: what is being bought, in the page's words")
        if not self.total.strip():
            raise ValueError("total is required: the checkout's own total, tax and fees included")

    @property
    def amount(self) -> str:
        return f"{self.total} {self.currency}".strip()

    def summary(self) -> str:
        parts = [f"{self.item} from {self.merchant}", f"total {self.amount}"]
        if self.holds_card:
            parts.append("holds a card")
        return "; ".join(parts)


@dataclass(frozen=True)
class PaymentStop:
    """The end of the line for a purchase, and the sentence that goes with it."""

    reason: StopReason
    message: str

    @property
    def paid(self) -> bool:
        """Always false, so a caller cannot read a stop as a success."""
        return False


def stop(
    purchase: Purchase,
    *,
    methods: tuple[str, ...] = (),
    approved: bool = False,
) -> PaymentStop:
    """What happens at the payment step: nothing, and here is why.

    ``methods`` are labels he recognises (``card ending 4321``); the runtime never
    holds a number. ``approved`` is his yes for *this* purchase, and even then the
    runtime does not charge: it hands him the page, because the card is his and the
    charge is his to make.
    """
    page = f" The page is {purchase.url}." if purchase.url else ""
    if not methods:
        return PaymentStop(
            StopReason.no_method,
            f"Payment stopped: there is no working way to pay on this machine, so "
            f"{purchase.summary()} was not paid and nothing was booked. Say that plainly, "
            f"do not retry, and do not say it is booked.{page}",
        )
    if not approved:
        return PaymentStop(
            StopReason.needs_approval,
            f"Payment needs his yes for this exact amount: {purchase.summary()}. Ask him "
            f"before anything is charged and wait for the answer; a saved card is not "
            f"permission.{page}",
        )
    return PaymentStop(
        StopReason.handover,
        f"Approved for {purchase.summary()}. The runtime holds no card, so the payment "
        f"itself is his to finish{page} Do not report the booking as paid until he says "
        f"it went through.",
    )


def method_labels(labels: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    """The configured ways to pay, with anything that looks like a card number dropped.

    A label is ``card ending 4321``. A full number never belongs in a config file, in a
    log or in a prompt, so one that turns up here is dropped rather than carried into
    the sentence the model reads.
    """
    out: list[str] = []
    for label in labels:
        text = " ".join(str(label).split())
        if not text:
            continue
        digits = sum(ch.isdigit() for ch in text)
        if digits >= 13:
            out.append("a saved card")
            continue
        out.append(text)
    return tuple(out)


__all__ = ["Purchase", "PaymentStop", "StopReason", "method_labels", "stop"]
