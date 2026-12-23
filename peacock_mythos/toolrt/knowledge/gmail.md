# Gmail: read his mail, send only when he says so

## gmail_search: find messages

- `query` (required): IMAP search words, for example `FROM "payoneer" SINCE 01-Dec-2026`.
- `limit` (optional, default 10).
- Read-only. Returns sender, subject, date and a short preview.

## gmail_read: one message

- `uid` (required): the id `gmail_search` returned.
- Read-only. One-time codes and password-reset links are removed before you see them.

## gmail_send: write to someone as him

- `to` (required), `subject` (required), `body` (required).
- This speaks as him to another person. It needs an approval, every time, and the
  approval shows the exact words.
- Never send a message he has not seen. Draft it, show it, then send on his word.

## Allowed and refused

- The mailbox password comes from the vault; it is never in your context.
- No deletions, no moving mail between folders, no filters.

## Failure modes

- `AUTHENTICATIONFAILED`: the app password is wrong or revoked. Say so; do not retry.
- An empty result: the query is too narrow. Try the sender's address alone.
- A message with an attachment: you get the text. Say the attachment exists and
  offer to read it another way.

## Examples

1. `{"query": "FROM \"payoneer\"", "limit": 5}`
2. `{"uid": "4821"}`
3. Draft, then send on his word:
   `{"to": "support@payoneer.com", "subject": "Account application status", "body": "..."}`

كلمات عربية: الجيميل، اقرأ الإيميل، ابحث في البريد، ابعت رسالة، الميل.
