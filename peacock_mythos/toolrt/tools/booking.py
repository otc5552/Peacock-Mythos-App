"""Booking: the step before money, and the stop at it.

Neither tool here books anything on its own. The runtime has no signed-in session on a
booking site, so a hold comes back as the exact request he can confirm, and a payment
comes back as :func:`peacock_mythos.toolrt.payments.stop`: it never charges, never says
a booking exists, and names the page to finish on.

The model cannot approve its own purchase. His yes is never an argument in the call -
it is the approval the app asks him for, and nothing in this module reads it from the
model's arguments.
"""

from __future__ import annotations

from typing import Any

from peacock_mythos.toolrt.payments import Purchase, method_labels, stop
from peacock_mythos.toolrt.registry import ToolSpec
from peacock_mythos.toolrt.tools.base import ToolContext


def _hold(ctx: ToolContext, args: dict[str, Any]) -> str:
    """A reservation, prepared: what to book, for whom, and the page to confirm on."""
    venue = str(args.get("venue") or "").strip()
    when = str(args.get("when") or "").strip()
    name = str(args.get("name") or "").strip()
    url = str(args.get("url") or "").strip()
    price = str(args.get("price") or "").strip()
    party = args.get("party")
    commits = bool(args.get("commits_to_payment"))
    if not venue or not when or not name:
        raise ValueError("venue, when and name are required")
    if not isinstance(party, int) or party < 1:
        raise ValueError("party must be a whole number of people, 1 or more")
    if commits and not price:
        raise ValueError(
            "price is required when the hold commits him to a paid booking: the page's own "
            "total, tax and fees included, never a number worked out here"
        )
    lines = [
        f"hold not placed: the runtime has no signed-in session on {venue}, so nothing was "
        "reserved.",
        f"What to hold: {party} at {venue}, {when}, under {name}.",
    ]
    if price:
        lines.append(f"The page shows {price}; that is the only price that counts.")
    if url:
        lines.append(f"The page is {url}.")
    if commits:
        stopped = stop(
            Purchase(
                merchant=venue,
                item=f"{party} at {venue} on {when}",
                total=price,
                url=url,
                holds_card=True,
            ),
            methods=method_labels(ctx.config.payment_methods),
        )
        lines.append(stopped.message)
    else:
        lines.append(
            "Open the page and confirm it, or run browser_act to click through it with an "
            "approval. Do not say it is booked before he confirms."
        )
    return "\n".join(lines)


def _pay(ctx: ToolContext, args: dict[str, Any]) -> str:
    """The payment step. It always stops, and it never reads his yes from the arguments."""
    purchase = Purchase(
        merchant=str(args.get("merchant") or "").strip(),
        item=str(args.get("item") or "").strip(),
        total=str(args.get("total") or "").strip(),
        currency=str(args.get("currency") or ctx.config.payment_currency).strip(),
        url=str(args.get("url") or "").strip(),
        holds_card=bool(args.get("holds_card")),
    )
    stopped = stop(purchase, methods=method_labels(ctx.config.payment_methods))
    return stopped.message


def tools(ctx: ToolContext) -> list[ToolSpec]:
    return [
        ToolSpec(
            name="booking_hold",
            description=(
                "Prepare a reservation or a ticket hold: the venue, the time, the party, the "
                "name and the page. Nothing is reserved; it returns the exact request to "
                "confirm. A hold that commits him to a paid booking also stops at payment."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "venue": {"type": "string", "minLength": 2},
                    "when": {"type": "string", "minLength": 4},
                    "party": {"type": "integer", "minimum": 1, "maximum": 50},
                    "name": {"type": "string", "minLength": 2},
                    "url": {"type": "string"},
                    "price": {"type": "string"},
                    "commits_to_payment": {"type": "boolean"},
                },
                "required": ["venue", "when", "party", "name"],
                "additionalProperties": False,
            },
            handler=lambda args: _hold(ctx, args),
            risk="danger",
            examples=[
                {
                    "venue": "مطعم",
                    "when": "2026-12-24 20:00",
                    "party": 2,
                    "name": "مصطفى",
                    "url": "https://example.com/booking",
                    "price": "450 EGP",
                    "commits_to_payment": True,
                }
            ],
        ),
        ToolSpec(
            name="booking_pay",
            description=(
                "The payment step of a booking or an online order. It never charges and never "
                "confirms a purchase: it stops, says why, and names the page where he pays "
                "himself."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "merchant": {"type": "string", "minLength": 2},
                    "item": {"type": "string", "minLength": 2},
                    "total": {"type": "string", "minLength": 1},
                    "currency": {"type": "string"},
                    "url": {"type": "string"},
                    "holds_card": {"type": "boolean"},
                },
                "required": ["merchant", "item", "total"],
                "additionalProperties": False,
            },
            handler=lambda args: _pay(ctx, args),
            risk="danger",
            examples=[
                {
                    "merchant": "مطعم",
                    "item": "عشاء لشخصين",
                    "total": "450",
                    "currency": "EGP",
                    "url": "https://example.com/checkout",
                }
            ],
        ),
    ]


__all__ = ["tools"]
