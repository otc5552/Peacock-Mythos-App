# web_search: find pages you do not have the address of

Use when the request is a question about the world and you have no URL.

## Inputs

- `query` (required): the words to search for. Keep it short and specific.
- `limit` (optional, default 5, at most 10).

## Allowed and refused

- Read-only. Nothing is posted anywhere.
- Results are titles, addresses and short excerpts. They are leads, not proof: open
  a page with `web_fetch` before you state a fact from it.

## Failure modes

- No results: the query is too narrow. Widen it once, then say you could not find it.
- Results that are all about a different meaning of the word: add the domain word
  ("python asyncio", not "python").

## Examples

1. `{"query": "llama.cpp grammar json schema server flag"}`
2. `{"query": "كيف أفتح حساب بنكي في الخارجة", "limit": 5}`

كلمات عربية: ابحث في الويب، دور على، ابحث على النت، نتائج البحث.
