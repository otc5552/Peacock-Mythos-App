# web_fetch: read one page

Use when you have a URL and need what is on the page: a documentation page, an
article, a price, a changelog. It is a plain GET, no browser, no JavaScript.

## Inputs

- `url` (required): a full address starting with `http://` or `https://`.
- `max_chars` (optional, default 8000): how much text to keep.

## Allowed and refused

- Public pages only. Localhost, private networks, the cloud metadata address and
  every non-public range are refused before the request is made.
- Redirects are followed up to five hops, and every hop is checked again.
- The body is cut at 8 MB. A PDF or a disk image is not text; use a page instead.

## Failure modes

- `refusing to fetch private/internal host`: the URL points inside the network. Do
  not retry with another spelling; choose a public source.
- `more than 5 redirects`: a redirect loop. Open the final address directly.
- A page that is empty or full of navigation: the content is rendered by
  JavaScript. Say so, or use `browser_read` if a browser is available.

## Examples

1. Read a documentation page.
   `{"url": "https://developers.googleblog.com/en/gemma-4-12b-the-developer-guide/"}`
   then quote the part you need and name the page.

2. Read a changelog entry.
   `{"url": "https://github.com/ggml-org/llama.cpp/releases", "max_chars": 4000}`

3. A page inside the local network.
   `{"url": "http://192.168.1.1/admin"}` is refused. Do not try `localhost` either.

كلمات عربية: افتح رابط، اقرأ صفحة، اقرأ مقال، جيب محتوى صفحة، صفحة ويب.
