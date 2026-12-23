# Khamsat: the Arabic freelance marketplace

## khamsat_search: find requests and services

- `query` (required): the words to look for, in Arabic or English.
- `limit` (optional, default 10).
- Read-only. Returns the title, the price if shown, the age and the address.

## khamsat_bid: offer to do a job

- `job_id` (required): the id from `khamsat_search`.
- `amount` (required): the price in dollars, as a number.
- `days` (required): how long the work takes.
- `message` (required): what he will deliver, in Arabic, in his voice.
- This commits him to a price and a deadline. It needs an approval, every time, and
  the approval shows the exact words and the amount.

## Allowed and refused

- Read pages the way a visitor does. No automated bidding loops, no messaging
  buyers on their behalf without an approval.
- Prices come from the page. Never guess a price the page does not show.

## Failure modes

- The page layout changed: `khamsat_search` returns nothing. Say so instead of
  inventing listings.
- A job already taken: the page says closed. Report it; do not bid.

## Examples

1. `{"query": "تطبيق اندرويد", "limit": 5}`
2. `{"job_id": "123456", "amount": 80, "days": 5, "message": "أسلمك تطبيق أندرويد كامل مع الكود والاختبارات."}`

كلمات عربية: خمسات، ابحث عن مشروع، قدّم عرض، سعر الخدمة، فريلانس.
