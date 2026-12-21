#!/usr/bin/env python3
"""Peacock web search + deep research for the Android sandbox. Stdlib only.

    peacock-search "query" [--max 8]
    peacock-search --fetch <url> [--chars 6000]
    peacock-search --research "topic" [--queries 3] [--pages 4]

Search uses DuckDuckGo Lite (no API key). Research runs several query
variants, fetches the top pages and prints extracted text with source URLs
so the model can cite them. Nothing here needs an account or a key.
"""
from __future__ import annotations

import argparse
import html
import re
import sys
import urllib.parse
import urllib.request
from html.parser import HTMLParser

UA = "Mozilla/5.0 (Linux; Android 14) PeacockMythos/4.5"


def _get(url: str, data: bytes | None = None, timeout: int = 25) -> str:
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(2_000_000)
        charset = resp.headers.get_content_charset() or "utf-8"
    return raw.decode(charset, errors="replace")


def _search_bing(query: str, max_results: int) -> list[dict]:
    url = "https://www.bing.com/search?" + urllib.parse.urlencode({"q": query})
    page = _get(url)
    results = []
    for href, title in re.findall(
            r'<h2[^>]*><a[^>]+href="(https?://[^"]+)"[^>]*>(.*?)</a>', page, re.S):
        results.append({
            "title": html.unescape(re.sub(r"<[^>]+>", "", title)).strip(),
            "url": html.unescape(href),
            "snippet": "",
        })
        if len(results) >= max_results:
            break
    return results


def search(query: str, max_results: int = 8) -> list[dict]:
    body = urllib.parse.urlencode({"q": query}).encode()
    try:
        page = _get("https://lite.duckduckgo.com/lite/", data=body)
    except Exception:
        return _search_bing(query, max_results)
    results = []
    # Lite layout: <a rel="nofollow" href="..." class='result-link'>title</a>
    # followed by <td class='result-snippet'>snippet</td>
    links = re.findall(
        r"<a[^>]+href=['\"]([^'\"]+)['\"][^>]*class=['\"]result-link['\"][^>]*>(.*?)</a>",
        page, re.S)
    snippets = re.findall(
        r"class=['\"]result-snippet['\"][^>]*>(.*?)</td>", page, re.S)
    for i, (href, title) in enumerate(links[:max_results]):
        url = href
        if "uddg=" in href:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
            url = qs.get("uddg", [href])[0]
        if url.startswith("//"):
            url = "https:" + url
        snippet = ""
        if i < len(snippets):
            snippet = html.unescape(re.sub(r"<[^>]+>", "", snippets[i])).strip()
        results.append({
            "title": html.unescape(re.sub(r"<[^>]+>", "", title)).strip(),
            "url": url,
            "snippet": re.sub(r"\s+", " ", snippet),
        })
    if not results:  # DDG sometimes serves a captcha page instead
        return _search_bing(query, max_results)
    return results


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "header", "footer", "nav"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        if tag in ("p", "br", "li", "h1", "h2", "h3", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.parts.append(data.strip())


def fetch_text(url: str, chars: int = 6000) -> str:
    parser = _Text()
    parser.feed(_get(url))
    text = "\n".join(p for p in parser.parts if p)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text[:chars]


def main() -> int:
    ap = argparse.ArgumentParser(prog="peacock-search")
    ap.add_argument("query", nargs="?", default="")
    ap.add_argument("--max", type=int, default=8)
    ap.add_argument("--fetch", metavar="URL")
    ap.add_argument("--chars", type=int, default=6000)
    ap.add_argument("--research", metavar="TOPIC")
    ap.add_argument("--queries", type=int, default=3)
    ap.add_argument("--pages", type=int, default=4)
    args = ap.parse_args()

    try:
        if args.fetch:
            print(fetch_text(args.fetch, args.chars))
            return 0
        if args.research:
            topic = args.research
            variants = [topic, f"{topic} شرح", f"{topic} latest"][:args.queries]
            seen: set[str] = set()
            picked: list[dict] = []
            for q in variants:
                for r in search(q, max_results=6):
                    if r["url"] not in seen:
                        seen.add(r["url"])
                        picked.append(r)
            print(f"# بحث: {topic}\n")
            for r in picked[:10]:
                print(f"- {r['title']}\n  {r['url']}\n  {r['snippet']}")
            for r in picked[:args.pages]:
                print(f"\n## {r['title']}\nالمصدر: {r['url']}\n")
                try:
                    print(fetch_text(r["url"], args.chars))
                except Exception as exc:  # keep going with other sources
                    print(f"(تعذر جلب الصفحة: {exc})")
            return 0
        if not args.query:
            ap.print_help()
            return 2
        results = search(args.query, args.max)
        if not results:
            print("لا نتائج. جرّب صياغة أخرى أو browser_use.")
            return 1
        for i, r in enumerate(results, 1):
            print(f"{i}. {r['title']}\n   {r['url']}\n   {r['snippet']}")
        return 0
    except Exception as exc:
        print(f"خطأ في البحث: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
