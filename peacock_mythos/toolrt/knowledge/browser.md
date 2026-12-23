# browser: a real page, when fetching is not enough

Two tools. Reading is free; acting needs an approval.

## browser_read: open a page and read it

- `url` (required).
- Read-only. Returns the visible text of the page after it runs.
- Use it when `web_fetch` came back empty or full of navigation: the page needs
  JavaScript.

## browser_act: click, type, press

- `action` (required): `click`, `type`, `press` or `scroll`.
- `target` (optional for `type` and `press`): the element reference the read gave.
- `text` (optional): what to type, or the key to press.
- Needs an approval every time: a click can submit a form, and typing can send.

## Allowed and refused

- No sign-in with a password the model can see. If a page asks for one, stop and
  say so; he signs in himself.
- No payments, no confirmations of a purchase, no accepting terms on his behalf.
- One action per call. Read the page again after each one.

## Failure modes

- `no browser`: the browser is not installed on this machine. Say so; do not pretend
  you read the page.
- An element reference that no longer exists: the page changed. Read it again and
  use the new reference.
- A page that never finishes loading: report it after one wait, not five.

## Examples

1. `{"url": "https://khamsat.com/community/requests"}`
2. `{"action": "click", "target": "n34"}`
3. `{"action": "type", "target": "n12", "text": "تطبيق اندرويد"}`

كلمات عربية: المتصفح، افتح صفحة، اضغط زر، اكتب في خانة، صفحة محتاجة جافاسكريبت.
