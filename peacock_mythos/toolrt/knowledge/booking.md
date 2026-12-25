# Booking: a table, a seat, a ticket, and the money at the end

## booking_hold: prepare the reservation

- `venue` (required): the place, in the page's own name.
- `when` (required): the day and the time, written the way the page writes them.
- `party` (required): how many people, a whole number.
- `name` (required): the name the booking goes under.
- `url` (optional): the page the booking happens on.
- `price` (optional): the total the page shows, exactly as it shows it. Required when
  the hold commits him to a paid booking.
- `commits_to_payment` (optional): true when confirming the hold takes money, holds a
  card or owes a fee for not turning up.
- Nothing is reserved. The answer is the exact request to confirm, and it needs an
  approval every time.

## booking_pay: the payment step

- `merchant` (required): who is being paid.
- `item` (required): what is being bought, in the page's words.
- `total` (required): the checkout's own final total, tax and fees included.
- `currency` (optional): the currency the checkout shows.
- `url` (optional): the checkout page.
- `holds_card` (optional): true when the purchase holds a card instead of charging it.
- This never charges and never confirms. It stops, says why, and names the page where
  he pays himself. Read the answer out plainly and stop; do not try again.

## Allowed and refused

- Reading a booking page is free: `browser_read` or `web_fetch`.
- Clicking through a booking page is `browser_act`, which asks first.
- Money is never the runtime's: no card is typed, no card is charged, and a saved card
  is not permission. Every purchase needs his yes for that exact amount, every time.
- Never say a booking is confirmed, paid or reserved unless he says it went through.
  With no working way to pay, say that plainly and give him the page.
- The total is the checkout's own total. Never add it up here, never round it, never
  send a smaller number and hope the rest fits.

## Failure modes

- No way to pay configured: the answer says so. Tell him, give him the page, and do not
  retry the same call.
- The page shows a different total from the one you were about to send: stop and report
  the page's total.
- The slot is gone: report it and offer the nearest one the page shows.

## Examples

1. `{"venue": "مطعم", "when": "2026-12-24 20:00", "party": 2, "name": "مصطفى", "url": "https://example.com/booking", "price": "450 EGP", "commits_to_payment": true}`
2. `{"merchant": "مطعم", "item": "عشاء لشخصين", "total": "450", "currency": "EGP", "url": "https://example.com/checkout"}`

كلمات عربية: احجز، حجز، مطعم، تذاكر، سينما، دفع، فيزا، كارت، العربون، تأكيد الحجز.
